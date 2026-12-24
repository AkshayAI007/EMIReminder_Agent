"""The mock borrowers, with due dates worked out from today so the demo never goes stale."""

import json
from datetime import date, timedelta
from pathlib import Path

FILE = Path(__file__).parent.parent / "data" / "borrowers.json"
HINDI = (  # noqa: SIM905
    "एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस "
    "इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस"
).split()
ENGLISH = (  # noqa: SIM905
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth "
    "fifteenth sixteenth seventeenth eighteenth nineteenth twentieth twenty-first twenty-second twenty-third "
    "twenty-fourth twenty-fifth twenty-sixth twenty-seventh twenty-eighth twenty-ninth thirtieth thirty-first"
).split()


def load() -> dict:
    return {b["borrower_id"]: b for b in json.loads(FILE.read_text(encoding="utf-8"))}


def details(borrower: dict, today: date) -> dict:
    """What the page shows, plus the values Saavi needs for this call. The agent is never sent the
    verification answers; `demo_answers` is only for the person playing the borrower."""
    due = today + timedelta(days=borrower["due_in_days"])
    status = "overdue" if due < today else "upcoming"
    month = due.strftime("%B")
    return {
        "borrower_id": borrower["borrower_id"],
        "name": borrower["name"],
        "loan_type": borrower["loan_type"],
        "amount": borrower["amount"],
        "due_date": due.isoformat(),
        "days_overdue": max((today - due).days, 0),
        "language": borrower["language"],
        "status": status,
        "demo_answers": {"mobile_last4": borrower["phone"][-4:], "date_of_birth": borrower["date_of_birth"]},
        "variables": {
            "customer_name": borrower["name_hi"],
            "customer_name_en": borrower["customer"],
            "emi_status": status,
            "emi_amount_hi": borrower["amount_hi"],
            "emi_amount_en": borrower["amount_en"],
            "due_date_hi": f"{HINDI[due.day - 1]} {month}",
            "due_date_en": f"{ENGLISH[due.day - 1]} {month}",
            "loan_type": borrower["loan_type"],
        },
    }
