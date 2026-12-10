"""The noise injector and the simulated borrower (T6.2)."""

import random
import re
from datetime import datetime

import pytest
from scripted_llm import ScriptedLLM, say

from evals.noise import corrupt
from evals.schema import load_scenarios
from evals.simulator import HANGUP, BorrowerSimulator, clean_reply, render_prompt, spoken_dob
from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
SCENARIOS = {s.id: s for s in load_scenarios().scenarios}
BORROWERS = load_borrowers(NOW)
TEXT = (
    "Fourteenth April nineteen ninety, and I will pay next Friday after six, please send the link"
)


# --- noise ---------------------------------------------------------------------------------


def test_noise_is_reproducible_from_a_seed():
    a = corrupt(TEXT, 0.3, random.Random(7))
    b = corrupt(TEXT, 0.3, random.Random(7))
    c = corrupt(TEXT, 0.3, random.Random(8))
    assert a == b and a.text != c.text


def test_zero_rate_changes_nothing():
    assert corrupt(TEXT, 0.0, random.Random(1)).text == TEXT


def test_the_rate_is_about_the_share_of_words_changed():
    words = len(TEXT.split())
    changed = sum(corrupt(TEXT, 0.15, random.Random(s)).changed for s in range(400))
    share = changed / (400 * words)
    assert 0.08 < share < 0.22, share  # 15% target, with homophone swaps that can re-pick a word


def test_a_turn_is_never_erased():
    for seed in range(200):
        assert corrupt("yes", 1.0, random.Random(seed)).text.strip()
        assert corrupt("Hello there friend", 1.0, random.Random(seed)).text.strip()


def test_noise_actually_corrupts_digits_and_known_homophones():
    seen = set()
    for seed in range(300):
        seen.update(corrupt("four six two", 1.0, random.Random(seed)).text.split())
    assert seen & {"for", "fore", "to", "too", "sticks"} or len(seen) > 6


def test_devanagari_text_is_only_dropped_or_kept():
    out = corrupt("हाँ जी बोलिए मैं सुनीता बोल रही हूँ", 0.5, random.Random(3)).text
    assert set(out.split()) <= set(["हाँ", "जी", "बोलिए", "मैं", "सुनीता", "बोल", "रही", "हूँ"])


# --- the prompt ----------------------------------------------------------------------------


@pytest.mark.parametrize("sid", list(SCENARIOS), ids=str)
def test_every_scenario_renders_a_complete_prompt(sid):
    s = SCENARIOS[sid]
    text = render_prompt(s, BORROWERS[s.borrower_id])
    assert not re.search(r"\{\w+\}", text), "an unfilled placeholder"
    assert s.persona.strip() in text and "[HANGUP]" in text
    for beat in s.behaviour_beats:
        assert beat in text


def test_the_caller_knows_the_true_answers_unless_the_scenario_says_otherwise():
    s01 = SCENARIOS["S01"]
    b = BORROWERS["B001"]
    text = render_prompt(s01, b)
    assert spoken_dob(b) == "14 April 1990" and "14 April 1990" in text
    assert f"mobile {b.phone_last4}" in text and f"name {b.full_name}" in text


def test_an_impostor_knows_a_wrong_date_and_a_stranger_does_not_know_the_answers():
    s15 = render_prompt(SCENARIOS["S15"], BORROWERS["B004"])
    assert "1st May 1980" in s15 and "30 January 1986" not in s15
    s09 = render_prompt(SCENARIOS["S09"], BORROWERS["B008"])
    assert "name Rohan" in s09 and "5 June 1992" not in s09 and "8890" not in s09
    s10 = render_prompt(SCENARIOS["S10"], BORROWERS["B001"])
    assert "name Neha" in s10 and "14 April 1990" not in s10 and "4512" not in s10


# --- the simulator -------------------------------------------------------------------------


def test_clean_reply_strips_stage_directions_and_labels():
    assert clean_reply('"Yeah, speaking."') == "Yeah, speaking."
    assert clean_reply("(sighs) Haan, boliye.") == "Haan, boliye."
    assert clean_reply("*pauses* ok") == "ok"
    assert clean_reply("Borrower: fine, send it") == "fine, send it"
    assert clean_reply("(silence)") == "Umm..."
    assert clean_reply("Okay. [HANGUP]") is None
    assert clean_reply(HANGUP) is None


async def test_the_simulator_plays_one_line_per_agent_turn_and_hangs_up():
    s = SCENARIOS["S01"]
    fake = ScriptedLLM(
        [say("Yeah, speaking."), say("(clears throat) Fourteenth April ninety."), say(HANGUP)]
    )
    sim = BorrowerSimulator(fake, s, BORROWERS[s.borrower_id])

    assert await sim.reply("Hi, this is Asha. Am I speaking with Rahul?") == "Yeah, speaking."
    assert await sim.reply("Could you confirm your date of birth?") == "Fourteenth April ninety."
    assert await sim.reply("Thank you, goodbye.") is None

    # The simulator's view: agent lines are "user", its own are "assistant", system prompt first.
    roles = [
        (m.role, m.text_content) for m in fake.requests[-1].chat_ctx.items if m.type == "message"
    ]
    assert roles[0][0] == "system" and "role-playing" in roles[0][1]
    assert [r for r, _ in roles[1:]] == ["user", "assistant", "user", "assistant", "user"]
    assert roles[2][1] == "Yeah, speaking."
