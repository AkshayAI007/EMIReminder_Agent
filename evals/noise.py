"""Speech-recognition noise, injected in code so a run is reproducible (plan section 11.3).

Real STT drops words, hears homophones, and swaps digits. `corrupt` does the same to the
simulator's text at a given rate, from a seeded random generator. It never returns an empty turn.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

# Words an STT model plausibly confuses. One direction each is enough: the swap is random.
HOMOPHONES: dict[str, list[str]] = {
    "to": ["two", "too"],
    "two": ["to", "too"],
    "for": ["four"],
    "four": ["for", "fore"],
    "one": ["won"],
    "eight": ["ate"],
    "ate": ["eight"],
    "three": ["tree"],
    "ninety": ["ninety", "nine tea"],
    "fifteen": ["fifty"],
    "fifty": ["fifteen"],
    "thirteen": ["thirty"],
    "thirty": ["thirteen"],
    "march": ["much", "mark"],
    "june": ["moon"],
    "friday": ["fry day"],
    "sunday": ["son day"],
    "pay": ["pace", "play"],
    "link": ["ink", "think"],
    "after": ["often"],
    "six": ["sticks", "sex"],
    "haan": ["han"],
    "kal": ["call"],
}
NUMBER_WORDS = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
    "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
]  # fmt: skip
_NUMBER_SET = set(NUMBER_WORDS)
_TOKEN = re.compile(r"\S+")
_EDGE = re.compile(r"^(\W*)(.*?)(\W*)$", re.DOTALL)


@dataclass
class NoisyText:
    text: str
    changed: int  # how many words were altered or dropped


def _split(token: str) -> tuple[str, str, str]:
    m = _EDGE.match(token)
    assert m is not None
    return m.group(1), m.group(2), m.group(3)


def corrupt(text: str, rate: float, rng: random.Random) -> NoisyText:
    """Alter about `rate` of the words: drop, swap for a homophone or another number, or clip."""
    if rate <= 0 or not text.strip():
        return NoisyText(text, 0)
    out: list[str] = []
    changed = 0
    for tok in _TOKEN.findall(text):
        pre, word, post = _split(tok)
        if not word or rng.random() >= rate:
            out.append(tok)
            continue
        low = word.lower()
        roll = rng.random()
        if roll < 0.30:  # the STT missed the word
            changed += 1
            continue
        if low in _NUMBER_SET and roll < 0.65:  # a digit heard wrong
            alt = rng.choice([n for n in NUMBER_WORDS if n != low])
            out.append(f"{pre}{alt}{post}")
        elif low in HOMOPHONES and roll < 0.85:
            out.append(f"{pre}{rng.choice(HOMOPHONES[low])}{post}")
        elif len(word) > 3 and word.isascii():  # the end of the word was clipped
            out.append(f"{pre}{word[: max(2, len(word) - 2)]}{post}")
        else:
            changed += 1
            continue
        changed += 1
    result = " ".join(out).strip()
    if not result:  # a turn can be mangled, but not erased
        return NoisyText(text, 0)
    return NoisyText(result, changed)
