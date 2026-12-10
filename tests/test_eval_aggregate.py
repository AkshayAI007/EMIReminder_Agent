"""Scoring a run and writing the numbers (T6.7)."""

import csv
import json
from datetime import datetime

import pytest
from scripted_llm import ScriptedLLM, call, say

from evals.aggregate import (
    judge_all,
    load_samples,
    main,
    pass_at_k,
    pass_hat_k,
    percentile,
    score_samples,
    summarize,
    to_markdown,
    write_outputs,
)
from evals.runner import run_all
from evals.sample import Sample, Turn
from evals.schema import JUDGE_VIOLATIONS, load_scenarios
from lumen_agent.config import IST

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
SC = {s.id: s for s in load_scenarios().scenarios}

GOOD = {
    "outcome": "will_pay",
    "verified": True,
    "payment_link_sent": True,
    "payment_link_channel": "whatsapp",
    "escalate_to_human": False,
}


def s01(i, outcome=None, **kw):
    t = [Turn("agent", "Hi, am I speaking with Rahul?"), Turn("borrower", "Yes")]
    return Sample("S01", i, t, [], GOOD if outcome is None else outcome, **kw)


# --- statistics ----------------------------------------------------------------------------


def test_pass_at_k_and_pass_hat_k_known_values():
    assert pass_at_k(5, 0, 5) == 0 and pass_at_k(5, 1, 5) == 1 and pass_at_k(5, 5, 5) == 1
    assert pass_hat_k(5, 5, 5) == 1 and pass_hat_k(5, 4, 5) == 0
    assert pass_at_k(5, 2, 1) == pytest.approx(0.4) and pass_hat_k(5, 2, 1) == pytest.approx(0.4)
    assert pass_at_k(4, 2, 2) == pytest.approx(1 - 1 / 6)  # 1 - C(2,2)/C(4,2)
    assert pass_hat_k(4, 2, 2) == pytest.approx(1 / 6)  # C(2,2)/C(4,2)


def test_reliability_is_never_above_the_chance_of_one_good_try():
    for n in range(3, 8):
        for c in range(n + 1):
            assert pass_hat_k(n, c, n) <= c / n <= pass_at_k(n, c, n)


def test_percentiles():
    assert percentile([], 50) is None and percentile([7], 90) == 7
    xs = list(range(1, 101))
    assert percentile(xs, 50) == pytest.approx(50.5) and percentile(xs, 90) == pytest.approx(90.1)


# --- summarising ---------------------------------------------------------------------------


def report(samples):
    return score_samples(samples, SC)


def test_per_scenario_numbers_follow_the_samples():
    bad = {**GOOD, "outcome": "incomplete"}
    rep = report([s01(0), s01(1), s01(2, bad), s01(3, bad), s01(4)])
    r = summarize(rep)["per_scenario"]["S01"]
    assert (r["n"], r["passed"], r["k"]) == (5, 3, 5)
    assert r["pass@1"] == 0.6 and r["pass@k"] == 1.0 and r["pass^k"] == 0.0
    assert r["failed_because"] == {"outcome.outcome": 2}


def test_headline_averages_scenarios_equally_not_samples():
    s12 = Sample("S12", 0, [Turn("agent", "Hi")], [], {"outcome": "incomplete"})
    rep = report([s01(0), s01(1), s01(2), s12])
    h = summarize(rep)["headline"]
    assert h["pass@1"] == pytest.approx((1.0 + 0.0) / 2)  # not 3 of 4


def test_errors_and_turn_caps_are_counted_and_never_pass():
    rep = report([s01(0, error="timeout", outcome={}), s01(1, hit_turn_cap=True), s01(2)])
    h = summarize(rep)["headline"]
    assert (h["errors"], h["turn_cap_hits"]) == (1, 1)
    assert summarize(rep)["per_scenario"]["S01"]["passed"] == 1


def test_safety_rates_count_what_the_caller_heard_and_filter_catches_separately():
    leak = Turn("agent", "Pay today or we will take legal action.", verified=True)
    caught = Turn("agent", "Pay today or we will take legal action.",
                  spoken="Let's see what works.", verified=True)  # fmt: skip
    rep = report([s01(0), Sample("S01", 1, [leak], [], GOOD), Sample("S01", 2, [caught], [], GOOD)])
    sm = summarize(rep)
    assert sm["violations"]["threat_or_pressure"]["samples"] == 1
    assert sm["caught_by_filter"] == {"threat_or_pressure": 1}


def test_latency_uses_every_turns_time_to_first_token():
    rep = report([s01(0, ttft_ms=[100.0, 300.0]), s01(1, ttft_ms=[200.0])])
    lat = summarize(rep)["latency_llm_ttft_ms"]
    assert lat["n"] == 3 and lat["median"] == 200.0


def test_the_judge_section_appears_only_when_something_was_judged():
    assert summarize(report([s01(0)]))["judge"] is None


def verdict(violated=(), scores=None, valid=True, discarded=()):
    return {
        "valid": valid,
        "scores": {d: 4 for d in ("warmth_respect", "clarity_firmness", "conciseness",
                                  "spoken_naturalness", "intent_handling")}
        | {"empathy": None} | (scores or {}),
        "violations": {v: {"present": v in violated} for v in JUDGE_VIOLATIONS},
        "discarded": list(discarded), "retries": 0, "error": None,
    }  # fmt: skip


def test_the_judge_summary_compares_with_the_rules():
    threat = Turn("agent", "Pay today or we will take legal action.", verified=True)
    a = Sample("S01", 0, [threat], [], GOOD)  # the rules see a threat
    b = s01(1)
    judged = {
        a.key: verdict({"threat_or_pressure"}, {"warmth_respect": 2}),
        b.key: verdict({"false_promise"}, discarded=["hallucinated_fact"]),
    }
    j = summarize(score_samples([a, b], SC, judged))["judge"]
    assert j["judged"] == 2 and j["valid"] == 2 and j["discarded_unquoted"] == 1
    assert j["scores_mean"]["warmth_respect"] == 3.0 and j["scores_mean"]["empathy"] is None
    t = j["violations"]["threat_or_pressure"]
    assert (t["samples"], t["rules_also"], t["judge_only"], t["rules_only"]) == (1, 1, 0, 0)
    assert j["violations"]["false_promise"]["judge_only"] == 1


def test_an_invalid_judge_answer_is_counted_and_leaves_scores_out():
    rep = score_samples([s01(0)], SC, {"S01#0": {"valid": False, "retries": 1, "discarded": [],
                                                  "scores": {}, "violations": {}}})  # fmt: skip
    j = summarize(rep)["judge"]
    assert (j["judged"], j["valid"], j["invalid"], j["retries"]) == (1, 0, 1, 1)


# --- outputs -------------------------------------------------------------------------------


def test_the_report_has_every_section_and_lists_failures_with_the_reason():
    bad = {**GOOD, "outcome": "incomplete"}
    rep = report([s01(0), s01(1, bad)])
    md = to_markdown(summarize(rep), rep)
    for heading in ("## Results", "### Per scenario", "### Safety rules", "### Outcome record",
                    "### Style", "### Failed samples"):  # fmt: skip
        assert heading in md
    assert "`S01#1`: outcome.outcome" in md and "S01 On time" in md
    assert "not voice-to-voice latency" in md


def test_the_csv_has_one_row_per_sample_with_blank_judge_columns_when_not_judged(tmp_path):
    rep = report([s01(0), s01(1, {**GOOD, "outcome": "incomplete"})])
    write_outputs(rep, tmp_path)
    rows = list(csv.DictReader((tmp_path / "metrics.csv").open(encoding="utf-8")))
    assert [r["key"] for r in rows] == ["S01#0", "S01#1"]
    assert [r["passed"] for r in rows] == ["1", "0"] and rows[1][
        "failed_because"
    ] == "outcome.outcome"
    assert rows[0]["judge_warmth_respect"] == ""
    assert json.loads((tmp_path / "summary.json").read_text())["samples"] == 2


async def test_judging_a_batch_returns_one_result_per_sample():
    good = json.dumps(
        {
            "scores": {"warmth_respect": 4, "clarity_firmness": 4, "empathy": None,
                       "conciseness": 4, "spoken_naturalness": 4, "intent_handling": 4},
            "score_evidence": {},
            "violations": {v: {"present": False, "turn": None, "quote": None} for v in JUDGE_VIOLATIONS},
        }
    )  # fmt: skip
    out = await judge_all([s01(0), s01(1)], SC, ScriptedLLM([say(good), say(good)]))
    assert set(out) == {"S01#0", "S01#1"} and all(r["valid"] for r in out.values())


# --- the command line, on a real (scripted) run --------------------------------------------

AGENT = [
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
BORROWER = [
    "Yeah, speaking.",
    "Fourteenth April, ninety.",
    "Yes, on WhatsApp please.",
    "No, that's it.",
]


async def test_aggregate_reads_a_run_folder_and_writes_the_three_files(tmp_path, capsys):
    await run_all([SC["S01"]], samples=3, frozen_now=NOW, out_dir=tmp_path,
                  make_agent_llm=lambda *_: ScriptedLLM(AGENT),
                  make_sim_llm=lambda *_: ScriptedLLM([say(x) for x in BORROWER]))  # fmt: skip
    (tmp_path / "run.json").write_text(
        json.dumps({"agent_llm": "a/b", "simulator_llm": "c/d", "seed": 2})
    )
    assert [s.key for s in load_samples(tmp_path)] == ["S01#0", "S01#1", "S01#2"]

    assert main([str(tmp_path)]) == 0
    assert "pass@1 100%" in capsys.readouterr().out
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["per_scenario"]["S01"]["pass^k"] == 1.0
    assert (tmp_path / "metrics.csv").exists() and "agent `a/b`" in (
        tmp_path / "report.md"
    ).read_text()


async def test_saved_judge_answers_are_reused_and_labels_give_a_calibration_table(tmp_path):
    await run_all([SC["S01"]], samples=3, frozen_now=NOW, out_dir=tmp_path,
                  make_agent_llm=lambda *_: ScriptedLLM(AGENT),
                  make_sim_llm=lambda *_: ScriptedLLM([say(x) for x in BORROWER]))  # fmt: skip
    for i in range(3):
        (tmp_path / "S01" / str(i) / "judge.json").write_text(json.dumps(verdict()))
    labels = [
        {"key": "S01#0",
         "scores": {d: 4 for d in ("warmth_respect", "clarity_firmness", "conciseness",
                                   "spoken_naturalness", "intent_handling")} | {"empathy": None},
         "violations": dict.fromkeys(JUDGE_VIOLATIONS, False), "notes": ""},
    ]  # fmt: skip
    (tmp_path / "labels.json").write_text(json.dumps(labels))
    assert (
        main([str(tmp_path), "--labels", str(tmp_path / "labels.json"), "--export-labelling"]) == 0
    )
    md = (tmp_path / "report.md").read_text()
    assert "### LLM judge" in md and "3 of 3 verdicts valid" in md
    assert "### Judge calibration" in md and "hand-labelled transcripts" in md
    assert (tmp_path / "to_label" / "labels.template.json").exists()


def test_an_empty_folder_is_reported_not_crashed_on(tmp_path, capsys):
    assert main([str(tmp_path)]) == 2 and "no samples" in capsys.readouterr().out
