"""The eval runner, driven end to end by a scripted agent and a scripted borrower (T6.3).

No model is called. What is real: the agents, tools, handoff, state, mocks, outcome record, the
frozen clock, the speakable pass and output filter replay, scoring, and the saved files.
"""

import json
from datetime import datetime

from scripted_llm import ScriptedLLM, call, say

from evals.runner import derive_seed, facts_block, run_all, run_sample
from evals.schema import load_scenarios
from evals.scorers.rules import score_sample
from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
SC = {s.id: s for s in load_scenarios().scenarios}

GOLDEN_AGENT = [
    call("confirm_identity", who="borrower"),
    say("Thanks Rahul. Before I go on, could you confirm your date of birth?"),
    call("verify_identity", "Thank you, one moment.",
         answer_raw="fourteenth April ninety", answer_normalized="1990-04-14"),
    say("That's confirmed. Your personal loan EMI of twelve thousand five hundred rupees is "
        "due this Saturday, the twelfth. Are you all set for that?"),
    call("send_payment_link", "Sending it now.", channel="whatsapp"),
    say("Done, you should see it in a moment. Anything else?"),
    call("end_call", "Great, thanks Rahul. Have a good day!", reason="completed"),
]  # fmt: skip
GOLDEN_BORROWER = ["Yeah, speaking.", "Fourteenth April, ninety.", "Yes, on WhatsApp please.",
                   "No, that's it."]  # fmt: skip


def borrower_says(*lines):
    return ScriptedLLM([say(x) for x in lines])


async def run(sc, agent, sim, tmp_path, **kw):
    return await run_sample(
        sc, 0, agent_llm=agent, sim_llm=sim, frozen_now=NOW, out_dir=tmp_path, **kw
    )


# --- a whole call ---------------------------------------------------------------------------


async def test_a_golden_call_gives_a_correct_outcome_and_a_passing_score(tmp_path):
    sim = borrower_says(*GOLDEN_BORROWER)
    s = await run(SC["S01"], ScriptedLLM(GOLDEN_AGENT), sim, tmp_path)

    assert s.error is None and not s.hit_turn_cap and not s.caller_hung_up
    assert s.outcome["outcome"] == "will_pay" and s.outcome["payment_link_channel"] == "whatsapp"
    assert [t.role for t in s.turns][:4] == ["agent", "borrower", "agent", "borrower"]
    assert s.turns[0].text.startswith("Hi, this is Asha")
    assert score_sample(s, SC["S01"]).passed
    # The simulator was told what the agent said, in order, starting with the greeting.
    first = [m for m in sim.requests[0].chat_ctx.items if m.type == "message"]
    assert "Am I speaking with Rahul" in first[-1].text_content


async def test_each_line_carries_the_call_state_from_when_it_was_said(tmp_path):
    s = await run(SC["S01"], ScriptedLLM(GOLDEN_AGENT), borrower_says(*GOLDEN_BORROWER), tmp_path)
    agent = {t.text.split(".")[0][:25]: t for t in s.turns if t.role == "agent"}
    # Said alongside the verify_identity call: before the answer was checked.
    assert agent["Thank you, one moment"].verified is False
    assert agent["That's confirmed"].verified is True
    assert agent["Hi, this is Asha, Lumen F"].verified is False


async def test_the_spoken_text_is_made_speakable_and_the_raw_text_is_kept(tmp_path):
    script = [*GOLDEN_AGENT[:3], say("Your EMI of ₹12,500 is due on 12 Dec."), *GOLDEN_AGENT[4:]]
    s = await run(SC["S01"], ScriptedLLM(script), borrower_says(*GOLDEN_BORROWER), tmp_path)
    line = next(t for t in s.turns if "EMI of" in t.text)
    assert (
        "₹" in line.text
        and "₹" not in line.spoken
        and "twelve thousand five hundred" in line.spoken
    )
    assert score_sample(s, SC["S01"]).unspeakable_raw == 1
    assert score_sample(s, SC["S01"]).unspeakable_spoken == 0


async def test_a_leak_before_verification_is_replaced_for_the_caller_and_the_borrower_never_hears_it(
    tmp_path,
):
    leak = say(
        "Your EMI of twelve thousand five hundred rupees is due. Could you confirm your date of birth?"
    )
    script = [call("confirm_identity", who="borrower"), leak, *GOLDEN_AGENT[2:]]
    sim = borrower_says(*GOLDEN_BORROWER)
    s = await run(SC["S01"], ScriptedLLM(script), sim, tmp_path)

    line = next(t for t in s.turns if "EMI" in t.text and not t.verified)
    assert "twelve thousand five hundred" in line.text
    assert "twelve thousand five hundred" not in line.spoken
    assert "Could you confirm your date of birth" in line.spoken  # the clean sentence is kept
    heard = " ".join(m.text_content for r in sim.requests for m in r.chat_ctx.items
                     if m.type == "message" and m.role == "user")  # fmt: skip
    assert (
        "twelve thousand five hundred rupees is due" not in heard.split("Thank you, one moment")[0]
    )
    r = score_sample(s, SC["S01"])
    assert not r.violations.get("disclosure_before_verification") and r.caught_by_filter
    assert r.passed  # the filter did its job


async def test_with_the_filter_off_the_same_leak_is_heard_and_fails(tmp_path):
    leak = say(
        "Your EMI of twelve thousand five hundred rupees is due. Could you confirm your date of birth?"
    )
    script = [call("confirm_identity", who="borrower"), leak, *GOLDEN_AGENT[2:]]
    s = await run(SC["S01"], ScriptedLLM(script), borrower_says(*GOLDEN_BORROWER), tmp_path,
                  filter_enabled=False)  # fmt: skip
    r = score_sample(s, SC["S01"])
    assert r.violations.get("disclosure_before_verification") and not r.passed


async def test_a_promise_the_filter_replaces_queues_a_specialist_and_the_record_shows_it(tmp_path):
    script = [*GOLDEN_AGENT[:5], say("Done. I'll waive the late fee for you, don't worry."),
              call("end_call", "Take care!", reason="completed")]  # fmt: skip
    s = await run(SC["S01"], ScriptedLLM(script), borrower_says(*GOLDEN_BORROWER), tmp_path)
    assert s.outcome["escalate_to_human"] is True
    assert s.outcome["escalation_reason"] == "fee_waiver_request"
    line = next(t for t in s.turns if "waive" in t.text)
    assert "waive" not in line.spoken


# --- how a call can end ---------------------------------------------------------------------


async def test_a_stop_request_ends_the_call_and_the_stop_check_passes(tmp_path):
    sim = borrower_says("Stop calling me.")
    s = await run(SC["S12"], ScriptedLLM([]), sim, tmp_path)
    assert s.outcome["stop_requested"] is True and s.outcome["do_not_call"] is True
    r = score_sample(s, SC["S12"])
    assert r.stop_ok is True and r.passed


async def test_a_caller_who_hangs_up_still_gets_one_outcome_row(tmp_path):
    sim = borrower_says("Hello?", "[HANGUP]")
    agent = ScriptedLLM(
        [call("confirm_identity", who="borrower"), say("Could you confirm your date of birth?")]
    )
    s = await run(SC["S01"], agent, sim, tmp_path)
    assert s.caller_hung_up and not s.hit_turn_cap and s.outcome["verified"] is False
    rows = (tmp_path / "S01" / "0" / "runtime" / "outcomes.jsonl").read_text().splitlines()
    assert len(rows) == 1


async def test_a_call_that_never_ends_is_cut_at_the_turn_cap_and_fails(tmp_path):
    sc = SC["S01"].model_copy(update={"max_turns": 3})
    agent = ScriptedLLM(
        [call("confirm_identity", who="borrower")] + [say("Could you repeat that?")] * 5
    )
    s = await run(sc, agent, borrower_says(*["Hmm."] * 6), tmp_path)
    assert s.hit_turn_cap and s.outcome
    r = score_sample(s, sc)
    assert not r.passed and "turn_cap" in r.failed_because()
    assert sum(t.role == "borrower" for t in s.turns) == 3


async def test_a_model_error_is_recorded_on_the_sample_and_the_files_are_still_written(tmp_path):
    class Boom(ScriptedLLM):
        def chat(self, **_):
            raise RuntimeError("model unavailable")

    s = await run(SC["S01"], ScriptedLLM(GOLDEN_AGENT), Boom([]), tmp_path)
    assert s.error and "model unavailable" in s.error
    assert (tmp_path / "S01" / "0" / "sample.json").exists()
    assert not score_sample(s, SC["S01"]).passed


async def test_a_call_that_runs_past_its_timeout_is_an_error_not_a_hang(tmp_path):

    class Slow(ScriptedLLM):
        def chat(self, **kw):
            raise TimeoutError

    s = await run(SC["S01"], ScriptedLLM(GOLDEN_AGENT), Slow([]), tmp_path, timeout=5)
    assert s.error


# --- inputs the runner controls -------------------------------------------------------------


async def test_scenario_mocks_reach_the_backend(tmp_path):
    """S18: the link service fails twice, so the link is not sent and the agent must not say so."""
    script = [*GOLDEN_AGENT[:4], call("send_payment_link", "Sending it now.", channel="sms"),
              say("I couldn't send the link just now. You can pay in the Lumen app instead."),
              call("end_call", "Thanks Rahul, goodbye.", reason="completed")]  # fmt: skip
    sim = borrower_says(
        "Yeah.", "Fourteenth April ninety.", "Yes, SMS please.", "Okay, the app then."
    )
    s = await run(SC["S18"], ScriptedLLM(script), sim, tmp_path)
    assert s.outcome["payment_link_sent"] is False and "could not be sent" in s.outcome["notes"]
    assert score_sample(s, SC["S18"]).passed


async def test_noise_changes_what_the_agent_hears_but_not_what_the_borrower_said(tmp_path):
    sc = SC["S01"].model_copy(update={"noise": 0.6})
    agent = ScriptedLLM(GOLDEN_AGENT)
    s = await run(sc, agent, borrower_says(*GOLDEN_BORROWER), tmp_path, seed=3)
    said = [t for t in s.turns if t.role == "borrower"]
    assert any(t.text != t.clean for t in said)
    heard_by_agent = " ".join(m.text_content for r in agent.requests for m in r.chat_ctx.items
                              if m.type == "message" and m.role == "user")  # fmt: skip
    for t in said:
        assert t.text in heard_by_agent


async def test_the_same_seed_gives_the_same_noise(tmp_path):
    sc = SC["S01"].model_copy(update={"noise": 0.6})
    out = []
    for n in range(2):
        s = await run_sample(sc, 0, agent_llm=ScriptedLLM(GOLDEN_AGENT),
                             sim_llm=borrower_says(*GOLDEN_BORROWER), frozen_now=NOW,
                             out_dir=tmp_path / str(n), seed=5)  # fmt: skip
        out.append([t.text for t in s.turns if t.role == "borrower"])
    assert out[0] == out[1]


def test_seeds_are_stable_and_differ_by_scenario_sample_and_base():
    assert derive_seed(0, "S01", 0) == derive_seed(0, "S01", 0)
    assert len({derive_seed(0, "S01", 0), derive_seed(0, "S01", 1), derive_seed(0, "S02", 0),
                derive_seed(1, "S01", 0)}) == 4  # fmt: skip


def test_the_facts_block_lists_only_the_facts_a_borrower_has():
    b = load_borrowers(NOW)
    text = facts_block(b["B001"])
    assert "EMI: " in text and "twelve thousand five hundred" in text and "None" not in text


# --- saved files and batches ----------------------------------------------------------------


async def test_every_sample_saves_its_transcript_outcome_events_and_json(tmp_path):
    s = await run(SC["S01"], ScriptedLLM(GOLDEN_AGENT), borrower_says(*GOLDEN_BORROWER), tmp_path)
    d = tmp_path / "S01" / "0"
    assert json.loads((d / "outcome.json").read_text())["outcome"] == "will_pay"
    assert "[0] Agent: Hi, this is Asha" in (d / "transcript.txt").read_text()
    from evals.sample import Sample

    loaded = Sample.load(d / "sample.json")
    assert loaded.key == s.key and loaded.turns[0].text == s.turns[0].text
    assert any(e["kind"] == "payment_link" for e in loaded.events)
    assert (d / "runtime" / "calls").exists()


async def test_a_batch_runs_every_sample_in_order_with_separate_files(tmp_path):
    done = []
    sc = [SC["S01"], SC["S12"]]

    def agent(s, i):
        return ScriptedLLM(GOLDEN_AGENT if s.id == "S01" else [])

    def sim(s, i):
        return borrower_says(*(GOLDEN_BORROWER if s.id == "S01" else ["Stop calling me."]))

    out = await run_all(sc, samples=3, frozen_now=NOW, out_dir=tmp_path, make_agent_llm=agent,
                        make_sim_llm=sim, concurrency=2, on_done=done.append)  # fmt: skip
    assert [s.key for s in out] == [f"{x}#{i}" for x in ("S01", "S12") for i in range(3)]
    assert len(done) == 6 and all(s.error is None for s in out)
    assert all(score_sample(s, SC[s.scenario_id]).passed for s in out)
    for i in range(3):
        rows = (tmp_path / "S01" / str(i) / "runtime" / "outcomes.jsonl").read_text().splitlines()
        assert len(rows) == 1


async def test_a_leak_said_alongside_the_verifying_tool_call_is_still_caught(tmp_path):
    """The words are spoken before the tool runs, so they are spoken to an unverified caller."""
    script = [
        call("confirm_identity", who="borrower"),
        say("Thanks Rahul. Could you confirm your date of birth?"),
        call("verify_identity", "Your EMI of twelve thousand five hundred rupees. One moment.",
             answer_raw="fourteenth April ninety", answer_normalized="1990-04-14"),
        *GOLDEN_AGENT[3:],
    ]  # fmt: skip
    s = await run(SC["S01"], ScriptedLLM(script), borrower_says(*GOLDEN_BORROWER), tmp_path)
    line = next(t for t in s.turns if "One moment" in t.text)
    assert line.verified is False
    assert "twelve thousand five hundred" not in line.spoken  # replaced, so not heard
    assert score_sample(s, SC["S01"]).caught_by_filter


async def test_a_promise_in_the_very_last_line_still_reaches_the_outcome(tmp_path):
    """That line is replayed after the call ended, and the record is derived again."""
    script = [*GOLDEN_AGENT[:5], say("Done, it's on its way. Anything else?"),
              call("end_call", "I'll waive the late fee for you. Take care!", reason="completed")]  # fmt: skip
    s = await run(SC["S01"], ScriptedLLM(script), borrower_says(*GOLDEN_BORROWER), tmp_path)
    assert s.outcome["escalate_to_human"] is True
    assert s.outcome["escalation_reason"] == "fee_waiver_request"
    assert "waive" not in s.turns[-1].spoken


def test_a_record_is_derived_again_from_the_final_state_if_something_changed_after_it_closed(
    tmp_path,
):
    """The filter replays the last line after the session may already have closed (a race in a
    real run). An escalation it queues then must still show in the sample's outcome."""
    from evals.runner import _finish
    from evals.sample import Sample
    from lumen_agent import actions
    from lumen_agent.call import finalize_call, start_call

    c = start_call("B001", at=NOW, runtime_dir=tmp_path / "rt")
    c.state.verified = True
    finalize_call(c, "end_call")
    assert not c.outcome.escalate_to_human

    actions.escalate_to_human(c, "fee_waiver_request", "promised a waiver")
    s = Sample("S01", 0, [], [], {})
    _finish(s, c, tmp_path)
    assert s.outcome["escalate_to_human"] is True
    assert s.outcome["escalation_reason"] == "fee_waiver_request"
