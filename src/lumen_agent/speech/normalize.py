"""Last line of defence before TTS: make any text speakable.

The LLM is given amounts and dates already in words, and told not to write digits. This module
catches what slips through ("₹12,500", "05/12", "**sure**") so the voice never reads symbols or
says "twelve comma five hundred". It runs on each sentence in ``tts_node``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date

from .dates import speak_date
from .numbers import number_words, rupees

# Applied to the final text. Keys are matched as whole words, case-sensitive.
PRONUNCIATIONS: dict[str, str] = {
    "EMI": "E M I",
    "EMIs": "E M Is",
    "UPI": "U P I",
    "NEFT": "N E F T",
    "SMS": "S M S",
    "OTP": "O T P",
}

_NUM = r"\d+(?:,\d{2,3})*"  # 12500, 12,500, 1,12,400 - but not a trailing comma
_CURRENCY = re.compile(
    rf"(?:₹|\bRs\.?|\bINR)\s*({_NUM})(?:\.\d{{1,2}})?|({_NUM})(?:\.\d{{1,2}})?\s*(?:rupees|रुपये|रुपए)"
)
_DATE_NUMERIC = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})\b")
_ORDINAL = re.compile(r"\b(\d{1,2})(st|nd|rd|th)\b")
_NUMBER = re.compile(_NUM)
_MARKDOWN = re.compile(r"[*_`#>]+|^\s*[-•]\s+", re.MULTILINE)
_SPACES = re.compile(r"\s+")


def _int(s: str) -> int:
    return int(s.replace(",", ""))


def _ordinal_words(n: int, lang: str) -> str:
    if lang == "hi":
        return number_words(n, "hi")
    from .dates import en_ordinal

    return en_ordinal(n)


def normalize_for_tts(
    text: str,
    lang: str = "en",
    today: date | None = None,
    names: Mapping[str, str] | None = None,
) -> str:
    """Rewrite digits, currency, numeric dates, symbols and acronyms into speakable words.

    `names` maps a Latin-script name to its Devanagari spelling. It applies only to Hindi, where
    the prompt asks for Devanagari names but the model sometimes writes "Rahul ji" anyway.
    """
    today = today or date.today()

    def currency(m: re.Match[str]) -> str:
        amount = m.group(1) or m.group(2)
        return rupees(_int(amount), lang)

    def numeric_date(m: re.Match[str]) -> str:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return speak_date(date(y, mo, d), today, lang, weekday=False)
        except ValueError:
            return m.group(0)

    def number(m: re.Match[str]) -> str:
        raw = m.group(0)
        digits = raw.replace(",", "")
        if len(digits) >= 7 and "," not in raw:
            # Phone or reference numbers: read digit by digit.
            return " ".join(number_words(int(c), lang) for c in digits)
        return number_words(int(digits), lang)

    text = _MARKDOWN.sub("", text)
    text = _CURRENCY.sub(currency, text)
    text = _DATE_NUMERIC.sub(numeric_date, text)
    text = _ORDINAL.sub(lambda m: _ordinal_words(int(m.group(1)), lang), text)
    text = _NUMBER.sub(number, text)
    for written, spoken in PRONUNCIATIONS.items():
        text = re.sub(rf"\b{re.escape(written)}\b", spoken, text)
    if lang == "hi" and names:
        for written, spoken in names.items():
            text = re.sub(rf"\b{re.escape(written)}\b", spoken, text)
    return _SPACES.sub(" ", text).strip()


def has_unspeakable(text: str) -> bool:
    """True if text still contains digits, currency symbols or markdown (an eval metric)."""
    return bool(re.search(r"[0-9०-९₹*#`]|\bRs\.?\s*\d", text))
