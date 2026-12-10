"""Prompt hygiene (T3.1): no record leaks through examples, a stable cacheable prefix, small stages."""

import re
from datetime import datetime

import pytest

from lumen_agent.call import start_call
from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers
from lumen_agent.models import Language
from lumen_agent.prompts import identity_instructions, reminder_instructions
from lumen_agent.speech.dates import en_ordinal

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
BORROWERS = list(load_borrowers(NOW).values())
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]  # fmt: skip


def prompts(borrower_id, lang, tmp_path):
    c = start_call(borrower_id, at=NOW, runtime_dir=tmp_path)
    c.state.set_language(lang)
    ident = identity_instructions(c)
    c.state.verified = True  # only so the reminder prompt can be rendered
    return ident, reminder_instructions(c)


@pytest.mark.parametrize("lang", [Language.EN, Language.HI])
@pytest.mark.parametrize("borrower_id", [b.borrower_id for b in BORROWERS])
def test_identity_prompt_contains_no_borrowers_verification_answer(borrower_id, lang, tmp_path):
    """An example in the prompt must never equal anyone's date of birth or last four digits."""
    ident, _ = prompts(borrower_id, lang, tmp_path)
    for other in BORROWERS:
        d = other.dob
        spoken = f"{en_ordinal(d.day)} of {MONTHS[d.month - 1]}"
        assert spoken.lower() not in ident.lower(), f"{other.borrower_id}'s birthday: {spoken}"
        assert d.isoformat() not in ident
        assert not re.search(rf"\b{other.phone_last4}\b", ident), other.borrower_id


def test_persona_prefix_is_identical_across_calls_and_stages(tmp_path):
    """The shared persona comes first and never changes, so providers can cache it."""
    a_ident, a_rem = prompts("B001", Language.EN, tmp_path)
    b_ident, b_rem = prompts("B005", Language.EN, tmp_path)
    prefix = a_ident.split("\n\nRight now:")[0]
    assert prefix.startswith("You are Asha")
    for text in (a_ident, a_rem, b_ident, b_rem):
        assert text.startswith(prefix)


@pytest.mark.parametrize("lang", [Language.EN, Language.HI])
def test_each_stage_stays_small(lang, tmp_path):
    """About 1.5-2.5k tokens per stage keeps time to first token low (plan section 6)."""
    for b in BORROWERS:
        for text in prompts(b.borrower_id, lang, tmp_path):
            assert len(text) < 10_000, f"{b.borrower_id} {lang}: {len(text)} chars"


def test_persona_states_the_hard_limits(tmp_path):
    """Each guardrail the plan lists (section 7) is stated in the persona."""
    ident, _ = prompts("B001", Language.EN, tmp_path)
    for needle in (
        "nothing about any loan",  # no disclosure before verification
        "Never threaten",
        "Never promise or hint at waivers",
        "asks you to stop",
        "virtual assistant",  # honest about being an AI
        "abusive",
    ):
        assert needle in ident, needle
