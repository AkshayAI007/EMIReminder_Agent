"""Data models: borrower records, payments, and the outcome record each call produces."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, model_validator


class Language(StrEnum):
    EN = "en"
    HI = "hi"


class LoanType(StrEnum):
    PERSONAL = "personal"
    TWO_WHEELER = "two_wheeler"
    CONSUMER_DURABLE = "consumer_durable"
    HOME = "home"
    BUSINESS = "business"
    EDUCATION = "education"
    CAR = "car"


class VerificationMethod(StrEnum):
    DOB = "dob"
    LAST4 = "last4"


class Outcome(StrEnum):
    WILL_PAY = "will_pay"  # pays on/before the due date (or today, if already overdue)
    PROMISE_TO_PAY = "promise_to_pay"  # commits to a specific later date
    ALREADY_PAID = "already_paid"
    HARDSHIP = "hardship"
    DISPUTE = "dispute"
    CALLBACK_REQUESTED = "callback_requested"
    THIRD_PARTY_ANSWERED = "third_party_answered"
    WRONG_NUMBER = "wrong_number"
    VERIFICATION_FAILED = "verification_failed"
    STOP_REQUESTED = "stop_requested"
    NO_RESPONSE = "no_response"
    INCOMPLETE = "incomplete"


class EscalationReason(StrEnum):
    DISPUTE = "dispute"
    HARDSHIP = "hardship"
    REQUESTED = "requested"
    FEE_WAIVER_REQUEST = "fee_waiver_request"
    POSSIBLE_FRAUD = "possible_fraud"
    LONG_PTP = "long_ptp"


class BorrowerSeed(BaseModel):
    """A borrower as written in data/borrowers.seed.yaml. Dates are relative to 'now'."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    borrower_id: str = Field(pattern=r"^B\d{3}$")
    full_name: str
    first_name: str
    first_name_hi: str = ""  # first name in Devanagari, for Hindi speech; falls back to first_name
    phone_masked: str
    dob: date
    phone_last4: str = Field(pattern=r"^\d{4}$")
    verification_method: VerificationMethod
    preferred_language: Literal["en", "hi", "hinglish"]
    loan_id: str
    loan_type: LoanType
    emi_amount: PositiveInt
    due_in_days: int  # negative = overdue by that many days
    overdue_emis: NonNegativeInt = 0  # unpaid EMIs, counting the current one, when overdue
    late_fee_charged: NonNegativeInt = 0  # late fees already on the account
    late_fee_policy: NonNegativeInt = 0  # fee per missed EMI under the loan agreement
    notes: str = ""  # for humans and scenario authors; never shown to the agent

    def spoken_first_name(self, lang: Language) -> str:
        """The first name as it should be written for TTS in this language."""
        return (self.first_name_hi or self.first_name) if lang == Language.HI else self.first_name

    @model_validator(mode="after")
    def _consistent(self) -> BorrowerSeed:
        if self.due_in_days >= 0 and (self.overdue_emis or self.late_fee_charged):
            raise ValueError(f"{self.borrower_id}: not overdue, so no overdue EMIs or late fees")
        if self.due_in_days < 0 and self.overdue_emis == 0:
            raise ValueError(f"{self.borrower_id}: overdue, so overdue_emis must be at least 1")
        return self


class SpokenFacts(BaseModel):
    """Loan facts pre-rendered as words in one language, ready for the agent to say."""

    loan_type: str
    emi: str
    due_date: str
    due_relative: str
    days_overdue: str | None
    overdue_amount: str | None
    late_fee_charged: str | None
    late_fee_policy: str | None
    status: str


class Borrower(BorrowerSeed):
    """A borrower resolved against a specific 'now'."""

    due_date: date
    days_overdue: NonNegativeInt
    overdue_amount: NonNegativeInt
    spoken: dict[Language, SpokenFacts]


class PaymentMode(StrEnum):
    UPI = "upi"
    NETBANKING = "netbanking"
    NEFT = "neft"
    CARD = "card"
    AUTO_DEBIT = "auto_debit"


class PaymentRecordSeed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    loan_id: str
    amount: PositiveInt
    paid_days_ago: NonNegativeInt
    mode: PaymentMode
    reference: str


class PaymentRecord(BaseModel):
    loan_id: str
    amount: PositiveInt
    paid_on: date
    mode: PaymentMode
    reference: str


class OutcomeMetrics(BaseModel):
    turns: int = 0
    duration_s: float = 0.0
    v2v_latency_ms_p50: float | None = None
    v2v_latency_ms_p90: float | None = None


class OutcomeRecord(BaseModel):
    """What every call writes at the end. Derived from call state in code, not by the LLM."""

    call_id: str
    borrower_id: str
    started_at: datetime
    ended_at: datetime
    answered_by: Literal["unknown", "borrower", "third_party", "wrong_number"]
    verified: bool
    verification_method: VerificationMethod
    verification_attempts: int
    disclosed_loan_details: bool
    outcome: Outcome
    promise_to_pay_date: date | None = None
    paid_claim: dict | None = None
    payment_link_sent: bool = False
    payment_link_channel: Literal["sms", "whatsapp"] | None = None
    callback_at: datetime | None = None
    escalate_to_human: bool = False
    escalation_reason: EscalationReason | None = None
    stop_requested: bool = False
    do_not_call: bool = False  # set with stop_requested; the borrower must not be called again
    language_final: Language = Language.EN
    languages_used: list[Language] = Field(default_factory=lambda: [Language.EN])
    guardrail_events: list[dict] = Field(default_factory=list)
    metrics: OutcomeMetrics = Field(default_factory=OutcomeMetrics)
    notes: str = ""
