"""Pronunciation (T3.3): what the voice is handed for names, brand terms and acronyms.

These check the text, not the audio. The listen test (do all eight names sound right in both
voices?) happens on the laptop with Inference TTS.
"""

import re
from datetime import datetime

import pytest

from lumen_agent.call import start_call
from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers
from lumen_agent.models import Language
from lumen_agent.prompts import greeting_line, identity_instructions, reminder_instructions
from lumen_agent.speech import normalize_for_tts
from lumen_agent.speech.stream import speakable

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
DEVANAGARI = re.compile(r"^[ऀ-ॿ]+$")
BORROWERS = list(load_borrowers(NOW).values())


def hindi_call(borrower_id, tmp_path):
    c = start_call(borrower_id, at=NOW, runtime_dir=tmp_path)
    c.state.set_language(Language.HI)
    return c


@pytest.mark.parametrize("b", BORROWERS, ids=lambda b: b.borrower_id)
def test_every_borrower_has_a_devanagari_first_name(b):
    assert DEVANAGARI.match(b.first_name_hi), f"{b.borrower_id}: {b.first_name_hi!r}"
    assert b.spoken_first_name(Language.HI) == b.first_name_hi
    assert b.spoken_first_name(Language.EN) == b.first_name


@pytest.mark.parametrize("b", BORROWERS, ids=lambda b: b.borrower_id)
def test_hindi_prompts_and_greeting_use_the_devanagari_name(b, tmp_path):
    c = hindi_call(b.borrower_id, tmp_path)
    c.state.verified = True  # only so the reminder prompt can be rendered
    greeting = greeting_line(c)
    assert b.first_name_hi in greeting
    assert not re.search(rf"\b{b.first_name}\b", greeting)
    for text in (identity_instructions(c), reminder_instructions(c)):
        assert b.first_name_hi in text
        # the Latin first name may not appear as an address, only inside the full name line
        assert f"first name {b.first_name}" not in text


def test_english_calls_keep_the_latin_name(tmp_path):
    c = start_call("B001", at=NOW, runtime_dir=tmp_path)
    assert "Rahul" in greeting_line(c) and "राहुल" not in greeting_line(c)


def test_normaliser_swaps_latin_names_only_in_hindi():
    names = {"Rahul": "राहुल"}
    assert normalize_for_tts("Rahul ji, नमस्ते", "hi", names=names) == "राहुल ji, नमस्ते"
    assert normalize_for_tts("Thanks, Rahul.", "en", names=names) == "Thanks, Rahul."
    assert normalize_for_tts("Rahulgupta", "hi", names=names) == "Rahulgupta"  # whole words only


async def test_stream_applies_names_across_chunk_boundaries():
    async def chunks():
        for c in ["Ra", "hul ji, aap", " theek hain?"]:
            yield c

    out = "".join([s async for s in speakable(chunks(), lambda: "hi", names={"Rahul": "राहुल"})])
    assert out == "राहुल ji, aap theek hain?"


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Your EMI is due.", "Your E M I is due."),
        ("Two EMIs are pending.", "Two E M Is are pending."),
        ("Pay by UPI or NEFT.", "Pay by U P I or N E F T."),
        ("Lumen Finance", "Lumen Finance"),  # TTS already says LOO-men; confirm in the listen test
    ],
)
def test_acronyms_are_spelled_and_brand_is_left_alone(text, spoken):
    assert normalize_for_tts(text, "en") == spoken
