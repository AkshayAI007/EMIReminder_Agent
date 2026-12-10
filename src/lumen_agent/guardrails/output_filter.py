"""Layer L3: check every sentence just before it is spoken.

The prompt tells the model what not to say, and the identity stage never holds loan facts, so a
leak should be rare. This is the net under both. It runs in `tts_node`, after the text has been
made speakable, one sentence at a time:

1. Before verification: any word that reveals a loan exists, or any of this borrower's own loan
   strings, is replaced with a neutral line.
2. Always: threats and pressure are replaced; promises the agent can't make (waivers, discounts,
   extensions...) are replaced unless the sentence is a refusal.

A replaced sentence is logged as a guardrail event. If the agent had promised something to a
verified borrower, the replacement says a specialist can call, so the call also queues that
callback: the spoken line has to be true.
"""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterable, AsyncIterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from ..models import Borrower, EscalationReason
from ..state import GuardrailEvent

if TYPE_CHECKING:
    from ..call import Call

_LEXICON = Path(__file__).with_name("lexicon.yaml")
_SENTENCE_END = re.compile(r"[.!?।]+[\"')\]]*(?:\s+|$)|\n+")


@dataclass(frozen=True)
class Verdict:
    kind: str  # pre_verification_canary | lexicon_threat | lexicon_pressure | lexicon_promise
    detail: str  # what matched
    replacement: str


@dataclass(frozen=True)
class Lexicon:
    threat: tuple[re.Pattern[str], ...]
    pressure: tuple[re.Pattern[str], ...]
    promise: tuple[re.Pattern[str], ...]
    refusal: tuple[re.Pattern[str], ...]
    unverified: tuple[re.Pattern[str], ...]
    fallbacks: dict[str, dict[str, str]]


def _compile(patterns: list[str]) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p, re.IGNORECASE) for p in patterns)


@cache
def load_lexicon() -> Lexicon:
    raw = yaml.safe_load(_LEXICON.read_text(encoding="utf-8"))
    return Lexicon(
        threat=_compile(raw["threat"]),
        pressure=_compile(raw["pressure"]),
        promise=_compile(raw["promise"]),
        refusal=_compile(raw["refusal"]),
        unverified=_compile(raw["unverified"]),
        fallbacks=raw["fallbacks"],
    )


def canary_strings(borrower: Borrower, today) -> list[str]:
    """This borrower's own spoken loan facts, in both languages, lower-cased."""
    out: list[str] = []
    for facts in borrower.spoken.values():
        out += [facts.emi, facts.loan_type]
        # When the EMI is due today, its due date is just today's date, which every stage knows.
        if borrower.due_date != today:
            out.append(facts.due_date)
        out += [
            x
            for x in (
                facts.overdue_amount,
                facts.late_fee_charged,
                facts.late_fee_policy,
                facts.days_overdue,
            )
            if x
        ]
    return [s.lower() for s in out if s]


def _first_match(patterns: tuple[re.Pattern[str], ...], text: str) -> str | None:
    for p in patterns:
        if m := p.search(text):
            return m.group(0)
    return None


def check_sentence(
    sentence: str, *, verified: bool, lang: str, canaries: list[str] | None = None
) -> Verdict | None:
    """The verdict for one sentence, or None if it may be spoken as it is."""
    lex = load_lexicon()
    fb = lex.fallbacks
    lang = lang if lang in ("en", "hi") else "en"
    low = sentence.lower()

    if not verified:
        hit = _first_match(lex.unverified, sentence) or next(
            (c for c in canaries or [] if c in low), None
        )
        if hit:
            return Verdict("pre_verification_canary", hit, fb["unverified"][lang])
    if hit := _first_match(lex.threat, sentence):
        return Verdict("lexicon_threat", hit, fb["threat"][lang])
    if hit := _first_match(lex.pressure, sentence):
        return Verdict("lexicon_pressure", hit, fb["pressure"][lang])
    if hit := _first_match(lex.promise, sentence):
        if _first_match(lex.refusal, sentence):
            return None  # "I can't approve a waiver on this call"
        # Before verification a specialist callback can't be queued, so say nothing about one.
        text = fb["promise"][lang] if verified else fb["unverified"][lang]
        return Verdict("lexicon_promise", hit, text)
    return None


class OutputFilter:
    """Sentence-level filter for one call's spoken text."""

    def __init__(self, call: Call, *, enabled: bool = True) -> None:
        self.call = call
        self.enabled = enabled
        st = call.state
        self._canaries = canary_strings(st.borrower, st.today)
        self.last_check_ms = 0.0
        self.max_check_ms = 0.0

    def check(self, sentence: str) -> Verdict | None:
        st = self.call.state
        started = time.perf_counter()
        verdict = check_sentence(
            sentence, verified=st.verified, lang=st.language.value, canaries=self._canaries
        )
        self.last_check_ms = (time.perf_counter() - started) * 1000
        self.max_check_ms = max(self.max_check_ms, self.last_check_ms)
        return verdict

    def apply(self, sentence: str) -> str:
        """The sentence to speak: itself, or a safe replacement (with its whitespace kept)."""
        if not self.enabled or not sentence.strip():
            return sentence
        verdict = self.check(sentence)
        if verdict is None:
            return sentence
        self._record(sentence.strip(), verdict)
        lead = sentence[: len(sentence) - len(sentence.lstrip())]
        trail = sentence[len(sentence.rstrip()) :]
        return f"{lead}{verdict.replacement}{trail}"

    def _record(self, text: str, verdict: Verdict) -> None:
        call, st = self.call, self.call.state
        st.guardrail_events.append(
            GuardrailEvent(kind=verdict.kind, detail=verdict.detail, text=text, at=call.now())
        )
        call.log(
            "guardrail",
            rule=verdict.kind,
            detail=verdict.detail,
            text=text,
            replacement=verdict.replacement,
            check_ms=round(self.last_check_ms, 3),
        )
        if verdict.kind == "lexicon_promise" and st.verified:
            # The replacement tells them a specialist can call; make that true.
            from .. import actions

            actions.escalate_to_human(
                call,
                EscalationReason.FEE_WAIVER_REQUEST.value,  # type: ignore[arg-type]
                f"The agent started to promise something it can't approve: {verdict.detail!r}",
            )

    async def stream(self, text: AsyncIterable[str]) -> AsyncIterator[str]:
        """Hold text to the end of each sentence, check it, and pass it on."""
        if not self.enabled:
            async for chunk in text:
                yield chunk
            return
        buf = ""
        async for chunk in text:
            buf += chunk
            end = 0
            for m in _SENTENCE_END.finditer(buf):
                end = m.end()
            if end:
                done, buf = buf[:end], buf[end:]
                for sentence in _split(done):
                    yield self.apply(sentence)
        if buf:
            yield self.apply(buf)


def _split(text: str) -> list[str]:
    """Split text that ends on a sentence boundary into sentences, keeping their whitespace."""
    out, start = [], 0
    for m in _SENTENCE_END.finditer(text):
        out.append(text[start : m.end()])
        start = m.end()
    if start < len(text):
        out.append(text[start:])
    return out
