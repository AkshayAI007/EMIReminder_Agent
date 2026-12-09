import json
from datetime import date, datetime

import pytest
from pydantic import ValidationError

from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers, load_ledger
from lumen_agent.mocks.services import (
    MockBackend,
    MockConfig,
    MockServiceError,
    validate_callback_time,
    validate_promise_date,
)
from lumen_agent.models import (
    BorrowerSeed,
    Language,
    Outcome,
    OutcomeRecord,
    VerificationMethod,
)
from lumen_agent.speech import has_unspeakable
from lumen_agent.telemetry.events import EventLogger, append_outcome, read_outcomes

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
FAST = MockConfig(latency_ms=(0, 0), seed=1)


@pytest.fixture(scope="module")
def borrowers():
    return load_borrowers(NOW)


def test_dataset_shape(borrowers):
    assert len(borrowers) == 8
    assert {b.verification_method for b in borrowers.values()} == set(VerificationMethod)
    assert {b.preferred_language for b in borrowers.values()} == {"en", "hi", "hinglish"}
    assert any(b.days_overdue for b in borrowers.values())
    assert any(b.due_date > NOW.date() for b in borrowers.values())


def test_dates_and_amounts_resolve_against_now(borrowers):
    b1, b3, b5 = borrowers["B001"], borrowers["B003"], borrowers["B005"]
    assert b1.due_date == date(2026, 12, 12) and b1.days_overdue == 0 and b1.overdue_amount == 0
    assert b3.due_date == date(2026, 11, 27) and b3.days_overdue == 12
    assert b3.overdue_amount == 2999 + 350
    assert b5.overdue_amount == 2 * 21750 + 1000


def test_spoken_facts_have_no_digits_or_symbols(borrowers):
    for b in borrowers.values():
        for lang in Language:
            for field, value in b.spoken[lang].model_dump().items():
                if value is not None:
                    assert not has_unspeakable(value), (b.borrower_id, lang, field, value)


def test_spoken_facts_read_naturally(borrowers):
    en = borrowers["B004"].spoken[Language.EN]
    assert en.emi == "one lakh twelve thousand four hundred rupees"
    assert en.status.startswith(
        "was due on Friday, the fourth of December, and is five days overdue"
    )
    hi = borrowers["B001"].spoken[Language.HI]
    assert hi.status == "शनिवार, बारह दिसंबर को due है, यानी तीन दिन बाद।"
    assert (
        borrowers["B002"].spoken[Language.EN].status
        == "is due today, Wednesday, the ninth of December."
    )


def test_seed_validation_rejects_inconsistent_rows():
    row = dict(
        borrower_id="B099", full_name="Test Person", first_name="Test", phone_masked="x",
        dob="1990-01-01", phone_last4="1234", verification_method="dob",
        preferred_language="en", loan_id="L", loan_type="personal", emi_amount=1000,
    )  # fmt: skip
    with pytest.raises(ValidationError):  # overdue but no overdue EMIs
        BorrowerSeed(**row, due_in_days=-3)
    with pytest.raises(ValidationError):  # not overdue but a late fee charged
        BorrowerSeed(**row, due_in_days=3, late_fee_charged=100)
    with pytest.raises(ValidationError):
        BorrowerSeed(**{**row, "phone_last4": "12a4"}, due_in_days=3)


async def test_payment_lookup_only_counts_this_cycle(borrowers, tmp_path):
    backend = MockBackend(ledger=load_ledger(NOW), config=FAST, runtime_dir=tmp_path)
    paid = await backend.check_payment_status(borrowers["B007"])
    assert paid is not None and paid.paid_on == date(2026, 12, 8)
    assert await backend.check_payment_status(borrowers["B001"]) is None  # last month's only
    assert await backend.check_payment_status(borrowers["B004"]) is None


async def test_payment_link_failure_injection_then_success(borrowers, tmp_path):
    cfg = MockConfig(latency_ms=(0, 0), link_fail_times=2)
    backend = MockBackend(ledger=[], config=cfg, runtime_dir=tmp_path, call_id="c1")
    for _ in range(2):
        with pytest.raises(MockServiceError):
            await backend.send_payment_link(borrowers["B001"], "sms", 12500)
    url = await backend.send_payment_link(borrowers["B001"], "whatsapp", 12500)
    assert url.startswith("https://pay.lumen.example/l/")
    rows = [json.loads(line) for line in (tmp_path / "outbox.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["channel"] == "whatsapp" and rows[0]["call_id"] == "c1"


def test_promise_and_callback_validation():
    today = NOW.date()
    assert validate_promise_date(date(2026, 12, 8), today, 30) == "past"
    assert validate_promise_date(date(2026, 12, 18), today, 30) == "ok"
    assert validate_promise_date(date(2027, 2, 1), today, 30) == "beyond_window"
    assert validate_callback_time(datetime(2026, 12, 9, 18, 0, tzinfo=IST), NOW) is not None
    assert validate_callback_time(datetime(2026, 12, 9, 9, 0, tzinfo=IST), NOW) is None  # past
    assert validate_callback_time(datetime(2026, 12, 9, 21, 0, tzinfo=IST), NOW) is None  # late


def test_event_log_and_outcome_store(tmp_path):
    log = EventLogger("c_test", runtime_dir=tmp_path)
    log.log("turn", role="agent", text="Hi, this is Asha")
    row = json.loads(log.path.read_text().splitlines()[0])
    assert row["kind"] == "turn" and row["text"] == "Hi, this is Asha"

    record = OutcomeRecord(
        call_id="c_test", borrower_id="B001", started_at=NOW, ended_at=NOW,
        answered_by="borrower", verified=True, verification_method="dob",
        verification_attempts=1, disclosed_loan_details=True, outcome=Outcome.PROMISE_TO_PAY,
        promise_to_pay_date=date(2026, 12, 18),
    )  # fmt: skip
    append_outcome(record, runtime_dir=tmp_path)
    assert read_outcomes(runtime_dir=tmp_path) == [record]
