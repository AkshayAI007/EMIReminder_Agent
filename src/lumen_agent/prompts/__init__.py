"""Build each agent's instructions from the prompt files and the call.

The persona block comes first and is the same for every call, so providers that cache prompt
prefixes can reuse it. Per-call details come after it. Loan facts are rendered only by
`reminder_instructions`, which only the post-verification agent uses.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from ..call import Call
from ..models import Language, VerificationMethod
from ..speech import speak_date, speak_time

_DIR = Path(__file__).parent


@cache
def _load(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


def _today_line(call: Call) -> str:
    t = call.now()
    spoken = speak_date(t.date(), t.date(), "en")
    return (
        f"Today is {spoken} ({t:%Y-%m-%d}), and the time is {speak_time(t)} ({t:%H:%M}) India "
        f"time. Use the numeric forms only in tool arguments."
    )


VERIFICATION_QUESTION = {
    (VerificationMethod.DOB, Language.EN): "their date of birth",
    (VerificationMethod.DOB, Language.HI): "their date of birth (जन्म तिथि)",
    (VerificationMethod.LAST4, Language.EN): (
        "the last four digits of their registered mobile number"
    ),
    (VerificationMethod.LAST4, Language.HI): (
        "the last four digits of their registered mobile number (मोबाइल नंबर के आख़िरी चार अंक)"
    ),
}

NORMALIZED_FORMAT = {
    VerificationMethod.DOB: "the date as YYYY-MM-DD, or empty if you couldn't make it out",
    VerificationMethod.LAST4: "just the four digits, or empty if you couldn't make them out",
}


def greeting_line(call: Call) -> str:
    first = call.state.borrower.spoken_first_name(call.state.language)
    if call.state.language == Language.HI:
        return (
            f"नमस्ते, मैं आशा, Lumen Finance की virtual assistant बोल रही हूँ। "
            f"क्या मेरी बात {first} जी से हो रही है?"
        )
    return f"Hi, this is Asha, Lumen Finance's virtual assistant. Am I speaking with {first}?"


def _with_language(call: Call, parts: list[str]) -> str:
    if call.state.language == Language.HI:
        parts.append(_load("hindi"))
    return "\n\n".join(parts)


def identity_instructions(call: Call) -> str:
    b = call.state.borrower
    stage = _load("identity").format(
        full_name=b.full_name,
        first_name=b.spoken_first_name(call.state.language),
        today_line=_today_line(call),
        greeting_line=greeting_line(call),
        verification_question=VERIFICATION_QUESTION[(b.verification_method, call.state.language)],
        normalized_format=NORMALIZED_FORMAT[b.verification_method],
    )
    return _with_language(call, [_load("persona"), stage])


def reminder_instructions(call: Call) -> str:
    st = call.state
    facts = st.borrower.spoken[st.language]
    stage = _load("reminder").format(
        first_name=st.borrower.spoken_first_name(st.language),
        today_line=_today_line(call),
        loan_type=facts.loan_type,
        emi=facts.emi,
        status=f"EMI {facts.status}" if st.language == Language.HI else f"The EMI {facts.status}",
        late_fee_policy=facts.late_fee_policy or "none",
    )
    return _with_language(call, [_load("persona"), stage])
