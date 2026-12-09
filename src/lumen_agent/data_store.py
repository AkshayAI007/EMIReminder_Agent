"""Load the seed data and resolve it against 'now': due dates, overdue amounts, spoken forms."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import yaml

from .config import get_settings, now
from .models import (
    Borrower,
    BorrowerSeed,
    Language,
    LoanType,
    PaymentRecord,
    PaymentRecordSeed,
    SpokenFacts,
)
from .speech import days, number_words, rupees, speak_date, speak_relative

# English loan names are used in Hindi too: people say "personal loan", not a translation.
LOAN_TYPE_EN = {
    LoanType.PERSONAL: "personal loan",
    LoanType.TWO_WHEELER: "two-wheeler loan",
    LoanType.CONSUMER_DURABLE: "consumer durable loan",
    LoanType.HOME: "home loan",
    LoanType.BUSINESS: "business loan",
    LoanType.EDUCATION: "education loan",
    LoanType.CAR: "car loan",
}


def _spoken(seed: BorrowerSeed, due: date, today: date, lang: Language) -> SpokenFacts:
    l = lang.value  # noqa: E741
    overdue_days = max(0, (today - due).days)
    overdue_amount = seed.emi_amount * seed.overdue_emis + seed.late_fee_charged
    due_date = speak_date(due, today, l)
    relative = speak_relative(due, today, l)
    emi = rupees(seed.emi_amount, l)
    fee_charged = rupees(seed.late_fee_charged, l) if seed.late_fee_charged else None
    fee_policy = rupees(seed.late_fee_policy, l) if seed.late_fee_policy else None
    overdue_words = rupees(overdue_amount, l) if overdue_days else None
    days_words = days(overdue_days, l) if overdue_days else None
    emi_count = number_words(seed.overdue_emis, l) if seed.overdue_emis > 1 else None

    if lang is Language.HI:
        if overdue_days:
            status = (
                f"{due_date} को due थी, और {days_words} से overdue है। बकाया रकम {overdue_words} है"
            )
            if emi_count and fee_charged:
                status += f", यानी {emi_count} EMI और {fee_charged} की late fee"
            elif emi_count:
                status += f", यानी {emi_count} EMI"
            elif fee_charged:
                status += f", जिसमें {fee_charged} की late fee शामिल है"
            status += "।"
        elif due == today:
            status = f"आज, {due_date} को due है।"
        else:
            status = f"{due_date} को due है, यानी {relative}।"
    else:
        if overdue_days:
            status = (
                f"was due on {due_date}, and is {days_words} overdue. "
                f"The overdue amount is {overdue_words}"
            )
            if emi_count and fee_charged:
                status += f", which is {emi_count} EMIs plus a late fee of {fee_charged}"
            elif emi_count:
                status += f", which is {emi_count} EMIs"
            elif fee_charged:
                status += f", including a late fee of {fee_charged}"
            status += "."
        elif due == today:
            status = f"is due today, {due_date}."
        else:
            status = f"is due on {due_date}, {relative}."

    return SpokenFacts(
        loan_type=LOAN_TYPE_EN[seed.loan_type],
        emi=emi,
        due_date=due_date,
        due_relative=relative,
        days_overdue=days_words,
        overdue_amount=overdue_words,
        late_fee_charged=fee_charged,
        late_fee_policy=fee_policy,
        status=status,
    )


def resolve_borrower(seed: BorrowerSeed, at: datetime) -> Borrower:
    today = at.date()
    due = today + timedelta(days=seed.due_in_days)
    return Borrower(
        **seed.model_dump(),
        due_date=due,
        days_overdue=max(0, (today - due).days),
        overdue_amount=seed.emi_amount * seed.overdue_emis + seed.late_fee_charged,
        spoken={lang: _spoken(seed, due, today, lang) for lang in Language},
    )


def _load_yaml(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or []


@lru_cache
def load_seeds(data_dir: Path | None = None) -> tuple[BorrowerSeed, ...]:
    data_dir = data_dir or get_settings().data_dir
    seeds = tuple(BorrowerSeed(**row) for row in _load_yaml(data_dir / "borrowers.seed.yaml"))
    ids = [s.borrower_id for s in seeds]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate borrower_id in borrowers.seed.yaml")
    return seeds


def load_borrowers(at: datetime | None = None, data_dir: Path | None = None) -> dict[str, Borrower]:
    at = at or now()
    return {s.borrower_id: resolve_borrower(s, at) for s in load_seeds(data_dir)}


def get_borrower(borrower_id: str, at: datetime | None = None) -> Borrower:
    borrowers = load_borrowers(at)
    if borrower_id not in borrowers:
        raise KeyError(f"unknown borrower_id {borrower_id!r}; known: {', '.join(borrowers)}")
    return borrowers[borrower_id]


def load_ledger(at: datetime | None = None, data_dir: Path | None = None) -> list[PaymentRecord]:
    at = at or now()
    data_dir = data_dir or get_settings().data_dir
    rows = [PaymentRecordSeed(**r) for r in _load_yaml(data_dir / "payments_ledger.seed.yaml")]
    return [
        PaymentRecord(
            loan_id=r.loan_id,
            amount=r.amount,
            paid_on=at.date() - timedelta(days=r.paid_days_ago),
            mode=r.mode,
            reference=r.reference,
        )
        for r in rows
    ]
