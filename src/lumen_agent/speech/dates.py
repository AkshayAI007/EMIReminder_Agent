"""Speak dates the way people say them: "Saturday, the twelfth of December", "शनिवार, बारह दिसंबर".

Weekday and month names are hard-coded rather than taken from the locale, so output
doesn't change with the machine's language settings.
"""

from __future__ import annotations

from datetime import date, datetime

from num2words import num2words

from .numbers import days, en_number, hi_number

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


def speak_time(t: datetime, lang: str = "en") -> str:
    """'six in the evening', 'ten thirty in the morning', 'शाम छह बजे', 'सुबह साढ़े दस बजे'."""
    h, m = t.hour, t.minute
    h12 = h % 12 or 12
    if lang == "hi":
        period = "सुबह" if 4 <= h < 12 else "दोपहर" if h < 16 else "शाम" if h < 20 else "रात"
        if m == 0:
            clock = f"{hi_number(h12)} बजे"
        elif m == 30:
            clock = {1: "डेढ़ बजे", 2: "ढाई बजे"}.get(h12, f"साढ़े {hi_number(h12)} बजे")
        else:
            clock = f"{hi_number(h12)} बजकर {hi_number(m)} मिनट"
        return f"{period} {clock}"
    if h == 12 and m == 0:
        return "twelve noon"
    period = "in the morning" if h < 12 else "in the afternoon" if h < 17 else "in the evening"
    if m == 0:
        clock = en_number(h12)
    elif m < 10:
        clock = f"{en_number(h12)} oh {en_number(m)}"
    else:
        clock = f"{en_number(h12)} {en_number(m)}"
    return f"{clock} {period}"


def speak_datetime(t: datetime, ref: date, lang: str = "en") -> str:
    """'tomorrow at six in the evening', 'Friday, the eleventh of December at ten in the morning'."""  # noqa: E501
    delta = (t.date() - ref).days
    day = (
        speak_relative(t.date(), ref, lang) if delta in (0, 1) else speak_date(t.date(), ref, lang)
    )
    if lang == "hi":
        return f"{day} {speak_time(t, 'hi')}"
    return f"{day} at {speak_time(t, 'en')}"
