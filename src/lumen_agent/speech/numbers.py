"""Speak numbers and rupee amounts the way people say them, in Indian English and Hindi.

Indian numbering groups by lakh (1,00,000) and crore (1,00,00,000), so 112400 is
"one lakh twelve thousand four hundred", not "one hundred twelve thousand four hundred".
"""

from __future__ import annotations

from num2words import num2words

# Hindi numbers 1-99 are irregular, so they are a lookup table rather than rules.
HI_0_99: tuple[str, ...] = (
    "शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ",
    "दस", "ग्यारह", "बारह", "तेरह", "चौदह", "पंद्रह", "सोलह", "सत्रह", "अठारह", "उन्नीस",
    "बीस", "इक्कीस", "बाईस", "तेईस", "चौबीस", "पच्चीस", "छब्बीस", "सत्ताईस", "अट्ठाईस", "उनतीस",
    "तीस", "इकतीस", "बत्तीस", "तैंतीस", "चौंतीस", "पैंतीस", "छत्तीस", "सैंतीस", "अड़तीस", "उनतालीस",
    "चालीस", "इकतालीस", "बयालीस", "तैंतालीस", "चवालीस", "पैंतालीस", "छियालीस", "सैंतालीस", "अड़तालीस", "उनचास",  # noqa: E501
    "पचास", "इक्यावन", "बावन", "तिरपन", "चौवन", "पचपन", "छप्पन", "सत्तावन", "अट्ठावन", "उनसठ",
    "साठ", "इकसठ", "बासठ", "तिरसठ", "चौंसठ", "पैंसठ", "छियासठ", "सड़सठ", "अड़सठ", "उनहत्तर",
    "सत्तर", "इकहत्तर", "बहत्तर", "तिहत्तर", "चौहत्तर", "पचहत्तर", "छिहत्तर", "सतहत्तर", "अठहत्तर", "उन्यासी",
    "अस्सी", "इक्यासी", "बयासी", "तिरासी", "चौरासी", "पचासी", "छियासी", "सत्तासी", "अट्ठासी", "नवासी",
    "नब्बे", "इक्यानबे", "बानबे", "तिरानबे", "चौरानबे", "पचानबे", "छियानबे", "सत्तानबे", "अट्ठानबे", "निन्यानबे",
)  # fmt: skip
assert len(HI_0_99) == 100

HI_CRORE, HI_LAKH, HI_THOUSAND, HI_HUNDRED = "करोड़", "लाख", "हज़ार", "सौ"


def en_number(n: int) -> str:
    """Indian-English cardinal: 112400 -> 'one lakh twelve thousand four hundred'."""
    if n < 0:
        return "minus " + en_number(-n)
    return num2words(n, lang="en_IN").replace(",", "")


def hi_number(n: int) -> str:
    """Hindi cardinal in Devanagari: 112400 -> 'एक लाख बारह हज़ार चार सौ'."""
    if n < 0:
        return "माइनस " + hi_number(-n)
    if n < 100:
        return HI_0_99[n]
    crore, rest = divmod(n, 10**7)
    lakh, rest = divmod(rest, 10**5)
    thousand, rest = divmod(rest, 1000)
    hundred, rest = divmod(rest, 100)
    parts: list[str] = []
    if crore:
        parts.append(f"{hi_number(crore)} {HI_CRORE}")
    if lakh:
        parts.append(f"{HI_0_99[lakh]} {HI_LAKH}")
    if thousand:
        parts.append(f"{HI_0_99[thousand]} {HI_THOUSAND}")
    if hundred:
        parts.append(f"{HI_0_99[hundred]} {HI_HUNDRED}")
    if rest:
        parts.append(HI_0_99[rest])
    return " ".join(parts)


def number_words(n: int, lang: str) -> str:
    return hi_number(n) if lang == "hi" else en_number(n)


def rupees(amount: int, lang: str = "en") -> str:
    """Whole-rupee amount in words: 12500 -> 'twelve thousand five hundred rupees'."""
    if lang == "hi":
        return f"{hi_number(amount)} {'रुपया' if amount == 1 else 'रुपये'}"
    return f"{en_number(amount)} {'rupee' if amount == 1 else 'rupees'}"


def days(n: int, lang: str = "en") -> str:
    """'twelve days' / 'one day' / 'बारह दिन'."""
    if lang == "hi":
        return f"{hi_number(n)} दिन"
    return f"{en_number(n)} {'day' if n == 1 else 'days'}"
