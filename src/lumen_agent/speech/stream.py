"""Normalise streamed LLM text for TTS without waiting for whole sentences when it's safe.

Plain words go out as soon as they are complete. Text with digits, currency or markdown is held
until the sentence ends, so "12," and "500" aren't normalised as two separate numbers.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterable, AsyncIterator, Callable, Mapping
from datetime import date

from .normalize import has_unspeakable, normalize_for_tts

_RISKY = re.compile(r"[0-9०-९₹*#`/_]|\bRs\b|\bINR\b", re.IGNORECASE)
# A sentence end: . ! ? or Devanagari danda, then whitespace; not the dot in "Rs. 500".
_SENTENCE_END = re.compile(r"(?<!\bRs)(?<!\brs)[.!?।]+[\"')\]]*\s+")


def _cut(buf: str) -> int:
    """How much of the buffer is safe to normalise now (0 = wait for more)."""
    if _RISKY.search(buf):
        ends = list(_SENTENCE_END.finditer(buf))
        return ends[-1].end() if ends else 0
    last_space = max(buf.rfind(" "), buf.rfind("\n"))
    return last_space + 1 if last_space >= 0 else 0


async def speakable(
    text: AsyncIterable[str],
    lang: Callable[[], str],
    today: date | None = None,
    on_unspeakable: Callable[[str], None] | None = None,
    names: Mapping[str, str] | None = None,
) -> AsyncIterator[str]:
    """Yield TTS-safe text. `on_unspeakable` sees each raw segment that needed fixing."""

    def emit(segment: str) -> str:
        if on_unspeakable and has_unspeakable(segment):
            on_unspeakable(segment)
        # normalize_for_tts trims; keep the edges so streamed pieces don't run together.
        lead = " " if segment[:1].isspace() else ""
        trail = " " if segment[-1:].isspace() else ""
        return lead + normalize_for_tts(segment, lang=lang(), today=today, names=names) + trail

    buf = ""
    async for chunk in text:
        buf += chunk
        n = _cut(buf)
        if n:
            out, buf = buf[:n], buf[n:]
            yield emit(out)
    if buf:
        yield emit(buf)
