from datetime import date

import pytest

from lumen_agent.speech import (
    days,
    en_number,
    has_unspeakable,
    hi_number,
    is_ambiguous_date_phrase,
    normalize_for_tts,
    parse_digits,
    parse_dob,
    rupees,
    speak_date,
    speak_relative,
)

TODAY = date(2026, 12, 9)  # Wednesday


@pytest.mark.parametrize(
    ("n", "en", "hi"),
    [
        (0, "zero", "शून्य"),
        (5, "five", "पाँच"),
        (49, "forty-nine", "उनचास"),
        (99, "ninety-nine", "निन्यानबे"),
        (100, "one hundred", "एक सौ"),
        (349, "three hundred and forty-nine", "तीन सौ उनचास"),
        (2999, "two thousand nine hundred and ninety-nine", "दो हज़ार नौ सौ निन्यानबे"),
        (12500, "twelve thousand five hundred", "बारह हज़ार पाँच सौ"),
        (112400, "one lakh twelve thousand four hundred", "एक लाख बारह हज़ार चार सौ"),
        (1000000, "ten lakh", "दस लाख"),
        (10000000, "one crore", "एक करोड़"),
        (123456789, "twelve crore thirty-four lakh fifty-six thousand seven hundred and eighty-nine",
         "बारह करोड़ चौंतीस लाख छप्पन हज़ार सात सौ नवासी"),
    ],
)  # fmt: skip
def test_numbers_use_indian_grouping(n, en, hi):
    assert en_number(n) == en
    assert hi_number(n) == hi


def test_rupees_and_days():
    assert rupees(12500) == "twelve thousand five hundred rupees"
    assert rupees(1) == "one rupee"
    assert rupees(12500, "hi") == "बारह हज़ार पाँच सौ रुपये"
    assert rupees(1, "hi") == "एक रुपया"
    assert days(1) == "one day"
    assert days(12, "hi") == "बारह दिन"


def test_speak_date():
    assert speak_date(date(2026, 12, 12), TODAY) == "Saturday, the twelfth of December"
    assert speak_date(date(2026, 12, 12), TODAY, weekday=False) == "the twelfth of December"
    assert (
        speak_date(date(2027, 1, 1), TODAY) == "Friday, the first of January, twenty twenty-seven"
    )
    assert speak_date(date(2026, 12, 12), TODAY, "hi") == "शनिवार, बारह दिसंबर"
    assert speak_date(date(2027, 1, 1), TODAY, "hi") == "शुक्रवार, एक जनवरी दो हज़ार सत्ताईस"


@pytest.mark.parametrize(
    ("offset", "en", "hi"),
    [
        (0, "today", "आज"),
        (1, "tomorrow", "कल"),
        (2, "in two days", "परसों"),
        (7, "in seven days", "सात दिन बाद"),
        (-1, "yesterday", "एक दिन पहले"),
        (-12, "twelve days ago", "बारह दिन पहले"),
    ],
)
def test_speak_relative(offset, en, hi):
    from datetime import timedelta

    d = TODAY + timedelta(days=offset)
    assert speak_relative(d, TODAY) == en
    assert speak_relative(d, TODAY, "hi") == hi


@pytest.mark.parametrize(
    ("said", "digits"),
    [
        ("4 5 1 2", "4512"),
        ("four five one two", "4512"),
        ("forty-five twelve", "4512"),
        ("double seven eight one", "7781"),
        ("it's 7781", "7781"),
        ("uh, six six two zero", "6620"),
        ("nine oh four seven", "9047"),
        ("चार पाँच एक दो", "4512"),
        ("char paanch ek do", "4512"),
        ("३३०६", "3306"),
    ],
)
def test_parse_digits(said, digits):
    assert parse_digits(said) == digits


@pytest.mark.parametrize(
    ("said", "dob"),
    [
        ("14 April 1990", date(1990, 4, 14)),
        ("fourteenth April ninety", date(1990, 4, 14)),
        ("April 14th, nineteen ninety", date(1990, 4, 14)),
        ("the 14th of April 1990", date(1990, 4, 14)),
        ("14/04/1990", date(1990, 4, 14)),
        ("1990-04-14", date(1990, 4, 14)),
        ("चौदह अप्रैल उन्नीस सौ नब्बे", date(1990, 4, 14)),
        ("eighteen march ninety nine", date(1999, 3, 18)),
        ("twenty fifth december seventy five", date(1975, 12, 25)),
        ("2 November 94", date(1994, 11, 2)),
        ("5 June two thousand", date(2000, 6, 5)),
    ],
)
def test_parse_dob(said, dob):
    assert parse_dob(said, ref_year=2026) == dob


@pytest.mark.parametrize("said", ["I don't remember", "18 march", "31 February 1990", ""])
def test_parse_dob_returns_none_when_unsure(said):
    assert parse_dob(said, ref_year=2026) is None


@pytest.mark.parametrize(
    ("phrase", "ambiguous"),
    [
        ("next Friday", True),
        ("this friday", True),
        ("Friday", True),
        ("kal de dungi", True),
        ("परसों", True),
        ("on the 1st", True),
        ("the 20th", True),
        ("20th", True),
        ("after salary", True),
        ("1 tarikh ko", True),
        ("15th December", False),
        ("the 15th of December", False),
        ("18 December", False),
        ("2026-12-18", False),
        ("tomorrow", False),
    ],
)
def test_ambiguous_date_phrases(phrase, ambiguous):
    assert is_ambiguous_date_phrase(phrase) is ambiguous


@pytest.mark.parametrize(
    ("text", "lang", "spoken"),
    [
        ("Your EMI is ₹12,500.", "en", "Your E M I is twelve thousand five hundred rupees."),
        ("That's Rs. 1,12,400, due today", "en",
         "That's one lakh twelve thousand four hundred rupees, due today"),
        ("12500 rupees", "en", "twelve thousand five hundred rupees"),
        ("₹12,500.00 only", "en", "twelve thousand five hundred rupees only"),
        ("due on 12/12/2026", "en", "due on the twelfth of December"),
        ("by the 5th", "en", "by the fifth"),
        ("**Sure**, I'll send it", "en", "Sure, I'll send it"),
        ("- first point", "en", "first point"),
        ("call 9876543210", "en", "call nine eight seven six five four three two one zero"),
        ("in 3 days", "en", "in three days"),
        ("₹12,500 की EMI", "hi", "बारह हज़ार पाँच सौ रुपये की E M I"),
        ("3 दिन", "hi", "तीन दिन"),
    ],
)  # fmt: skip
def test_normalize_for_tts(text, lang, spoken):
    out = normalize_for_tts(text, lang, today=TODAY)
    assert out == spoken
    assert not has_unspeakable(out)


def test_has_unspeakable():
    assert has_unspeakable("₹12")
    assert has_unspeakable("pay 500 now")
    assert has_unspeakable("**bold**")
    assert has_unspeakable("१२")
    assert not has_unspeakable("twelve thousand five hundred rupees")
