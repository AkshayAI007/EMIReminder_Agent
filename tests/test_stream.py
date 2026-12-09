from datetime import date

import pytest

from lumen_agent.speech import has_unspeakable
from lumen_agent.speech.stream import speakable

TODAY = date(2026, 12, 9)


async def _run(chunks, lang="en"):
    async def gen():
        for c in chunks:
            yield c

    flagged: list[str] = []
    out = [s async for s in speakable(gen(), lambda: lang, TODAY, flagged.append)]
    return out, "".join(out), flagged


async def test_plain_words_stream_word_by_word():
    out, text, flagged = await _run(["Sure, I'll ", "send it", " now. Anything ", "else?"])
    assert text == "Sure, I'll send it now. Anything else?"
    assert out[0] == "Sure, I'll "  # released before the sentence ends
    assert not flagged


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        (
            ["Your EMI of ₹12,", "500 is due."],
            "Your E M I of twelve thousand five hundred rupees is due.",
        ),
        (
            ["That's Rs. 4,250", " in total. Thanks!"],
            "That's four thousand two hundred and fifty rupees in total. Thanks!",
        ),
        (["Due on 12/12/2026", ", okay?"], "Due on the twelfth of December, okay?"),
        (["**Done.** ", "Bye."], "Done. Bye."),
    ],
)
async def test_risky_text_is_held_to_the_sentence_end(chunks, expected):
    _, text, flagged = await _run(chunks)
    assert text == expected
    assert flagged and not has_unspeakable(text)


async def test_hindi_amount():
    _, text, _ = await _run(["आपकी EMI ₹2,999 ", "है।"], lang="hi")
    assert text == "आपकी E M I दो हज़ार नौ सौ निन्यानबे रुपये है।"
