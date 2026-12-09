"""Parse what a borrower says into digits and dates, as a code-side cross-check on the LLM.

The LLM also gives its own normalised reading of the answer; verification accepts a match from
either. These parsers exist so a misheard or oddly phrased answer can still be checked in code,
and so a transcript can be audited without an LLM.
"""

from __future__ import annotations

import re
from datetime import date

from .dates import EN_MONTHS, HI_MONTHS
from .numbers import HI_0_99

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_UNITS = {
    # English
    "zero": 0, "oh": 0, "o": 0, "nought": 0, "nil": 0,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9,
    # Hindi in Devanagari
    "शून्य": 0, "ज़ीरो": 0, "जीरो": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4,
    "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "छे": 6, "सात": 7, "आठ": 8, "नौ": 9,
    # Hindi, romanised (how STT often writes Hinglish)
    "shunya": 0, "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4,
    "paanch": 5, "panch": 5, "chhe": 6, "che": 6, "chheh": 6, "chhah": 6,
    "saat": 7, "aath": 8, "aat": 8, "nau": 9,
}  # fmt: skip
_TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}  # fmt: skip
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip
_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
    "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13,
    "fourteenth": 14, "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18,
    "nineteenth": 19, "twentieth": 20, "thirtieth": 30,
}  # fmt: skip
_HI_NUMBERS = {word: n for n, word in enumerate(HI_0_99)}
_MULTIPLIERS = {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3}
_MONTHS = {name.lower(): i + 1 for i, name in enumerate(EN_MONTHS)}
_MONTHS.update({name.lower()[:3]: i + 1 for i, name in enumerate(EN_MONTHS)})
_MONTHS["sept"] = 9
_MONTHS.update({name: i + 1 for i, name in enumerate(HI_MONTHS)})
_MONTHS.update({"फरवरी": 2, "सितम्बर": 9, "अक्तूबर": 10, "नवम्बर": 11, "दिसम्बर": 12})


def _tokens(text: str) -> list[str]:
    text = text.translate(_DEVANAGARI_DIGITS).lower()
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text)  # 14th -> 14
    return [t for t in re.split(r"[\s,.\-/:;!?'\"()]+", text) if t]


def parse_digits(text: str) -> str:
    """Spoken digit string to digits: 'four five one two', 'forty-five twelve',
    'double seven eight one', 'चार पाँच एक दो' -> '4512', '4512', '7781', '4512'."""
    toks = _tokens(text)
    out: list[str] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if t.isdigit():
            out.append(t)
        elif t in _MULTIPLIERS and nxt is not None and (nxt in _UNITS or nxt.isdigit()):
            digit = nxt if nxt.isdigit() else str(_UNITS[nxt])
            out.append(digit * _MULTIPLIERS[t])
            i += 1
        elif t in _UNITS:
            out.append(str(_UNITS[t]))
        elif t in _TEENS:
            out.append(str(_TEENS[t]))
        elif t in _TENS:
            if nxt in _UNITS and _UNITS[nxt] > 0:
                out.append(str(_TENS[t] + _UNITS[nxt]))
                i += 1
            else:
                out.append(str(_TENS[t]))
        elif t in _HI_NUMBERS and _HI_NUMBERS[t] >= 10:
            out.append(str(_HI_NUMBERS[t]))
        elif t in ("hundred", "सौ") and out:
            out.append("00")
        i += 1
    return "".join(out)


def _numbers_and_months(text: str) -> list[tuple[str, int]]:
    """Reduce speech to a sequence of ('num', n) / ('ord', n) / ('month', m) items."""
    toks = _tokens(text)
    items: list[tuple[str, int]] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if t in _MONTHS:
            items.append(("month", _MONTHS[t]))
        elif t.isdigit():
            items.append(("num", int(t)))
        elif t in _ORDINALS:
            items.append(("ord", _ORDINALS[t]))
        elif t in _TENS and nxt in _ORDINALS and _ORDINALS[nxt] < 10:  # twenty fourth
            items.append(("ord", _TENS[t] + _ORDINALS[nxt]))
            i += 1
        elif t in _TENS and nxt in _UNITS and _UNITS[nxt] > 0:  # ninety nine
            items.append(("num", _TENS[t] + _UNITS[nxt]))
            i += 1
        elif t in _TENS:
            items.append(("num", _TENS[t]))
        elif t in _TEENS:
            items.append(("num", _TEENS[t]))
        elif t in _UNITS and t not in ("o", "oh", "do"):
            items.append(("num", _UNITS[t]))
        elif t in _HI_NUMBERS:
            items.append(("num", _HI_NUMBERS[t]))
        elif t in ("hundred", "सौ") and items and items[-1][0] == "num":
            items[-1] = ("hundred", items[-1][1] * 100)
        elif t in ("thousand", "हज़ार", "हजार") and items and items[-1][0] == "num":
            items[-1] = ("hundred", items[-1][1] * 1000)
        i += 1
    # Merge "nineteen ninety" / "उन्नीस सौ नब्बे" / "two thousand five" into years.
    merged: list[tuple[str, int]] = []
    for kind, n in items:
        if merged:
            pk, pn = merged[-1]
            if pk == "hundred" and kind == "num" and n < 100:
                merged[-1] = ("num", pn + n)
                continue
            if pk == "num" and pn in (19, 20) and kind == "num" and n < 100:
                merged[-1] = ("num", pn * 100 + n)
                continue
        merged.append((kind, n))
    return [("num", n) if k == "hundred" else (k, n) for k, n in merged]


def _full_year(y: int, ref_year: int) -> int:
    if y >= 100:
        return y
    return 1900 + y if y > ref_year % 100 else 2000 + y


def parse_dob(text: str, ref_year: int) -> date | None:
    """Spoken or written date of birth -> date. Day-month-year is assumed for all-numeric input.

    Handles '14 April 1990', 'fourteenth April ninety', 'April 14th, nineteen ninety',
    '14/04/1990', '1990-04-14', 'चौदह अप्रैल उन्नीस सौ नब्बे'. Returns None if unsure.
    """
    iso = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    if iso:
        try:
            return date(int(iso[1]), int(iso[2]), int(iso[3]))
        except ValueError:
            return None
    items = _numbers_and_months(text)
    months = [n for k, n in items if k == "month"]
    nums = [(k, n) for k, n in items if k in ("num", "ord")]
    if len(months) == 1:
        month = months[0]
        # Day: the first ordinal, else the first number that can be a day of the month.
        day_idx = next((i for i, (k, _) in enumerate(nums) if k == "ord"), None)
        if day_idx is None:
            day_idx = next((i for i, (_, n) in enumerate(nums) if 1 <= n <= 31), None)
        if day_idx is None:
            return None
        day = nums[day_idx][1]
        # Year: the last remaining plain number.
        others = [n for i, (k, n) in enumerate(nums) if i != day_idx and k == "num"]
        if not others:
            return None
        year = _full_year(others[-1], ref_year)
    elif not months and len(nums) == 3:
        day, month, year = nums[0][1], nums[1][1], _full_year(nums[2][1], ref_year)
    else:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


_AMBIGUOUS_DATE = re.compile(
    r"\b(next|this|coming)\s+(week|month|mon|tues|wednes|thurs|fri|satur|sun)"
    r"|\b(mon|tues|wednes|thurs|fri|satur|sun)day\b"
    r"|\b(kal|parso|parson)\b|कल|परसों"
    r"|\b(the\s+)?\d{1,2}(st|nd|rd|th)\b(?!\s+(of\s+)?[a-z]{3})|\bthe\s+\d{1,2}\b(?!\s+(of\s+)?[a-z]{3})"
    r"|\b(end|start|beginning)\s+of\b|\bsalary\b|\btarikh\b|तारीख",
    re.IGNORECASE,
)


def is_ambiguous_date_phrase(text: str) -> bool:
    """True for phrases people resolve differently ('next Friday', 'kal', 'on the 1st').

    The agent reads every promised date back anyway; this flag is logged so evals can check
    that the read-back happened for the risky phrasings in particular.
    """
    return bool(_AMBIGUOUS_DATE.search(text))
