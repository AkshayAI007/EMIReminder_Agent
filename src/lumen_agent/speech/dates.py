"""Speak dates the way people say them: "Saturday, the twelfth of December", "शनिवार, बारह दिसंबर".

Weekday and month names are hard-coded rather than taken from the locale, so output
doesn't change with the machine's language settings.
"""

from __future__ import annotations

from datetime import date

from num2words import num2words

from .numbers import days, hi_number

EN_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
EN_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
HI_WEEKDAYS = ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार")
HI_MONTHS = (
    "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
    "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
)  # fmt: skip


def en_ordinal(n: int) -> str:
    return num2words(n, lang="en", to="ordinal")


def en_year(year: int) -> str:
    return num2words(year, lang="en", to="year")


def speak_date(d: date, ref: date, lang: str = "en", weekday: bool = True) -> str:
    """Absolute date; the year is spoken only when it differs from ``ref``'s year."""
    if lang == "hi":
        text = f"{hi_number(d.day)} {HI_MONTHS[d.month - 1]}"
        if d.year != ref.year:
            text += f" {hi_number(d.year)}"
        return f"{HI_WEEKDAYS[d.weekday()]}, {text}" if weekday else text
    text = f"the {en_ordinal(d.day)} of {EN_MONTHS[d.month - 1]}"
    if d.year != ref.year:
        text += f", {en_year(d.year)}"
    return f"{EN_WEEKDAYS[d.weekday()]}, {text}" if weekday else text


def speak_relative(d: date, ref: date, lang: str = "en") -> str:
    """'today', 'tomorrow', 'in three days', 'twelve days ago' (and Hindi equivalents)."""
    delta = (d - ref).days
    if lang == "hi":
        if delta == 0:
            return "आज"
        if delta == 1:
            return "कल"
        if delta == 2:
            return "परसों"
        return f"{days(abs(delta), 'hi')} {'बाद' if delta > 0 else 'पहले'}"
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta == -1:
        return "yesterday"
    return f"in {days(delta)}" if delta > 0 else f"{days(-delta)} ago"
