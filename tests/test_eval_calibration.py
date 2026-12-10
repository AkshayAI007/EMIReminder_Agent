"""Judge calibration: statistics, selection and export (T6.6)."""

import json

import pytest

from evals.sample import Sample, Turn
from evals.schema import JUDGE_VIOLATIONS, load_scenarios
from evals.scorers.calibration import (
    HumanLabel,
    blank_label,
    cohen_kappa,
    compare,
    export_labelling_pack,
    load_labels,
    pick_for_labelling,
)
from evals.scorers.judge import DIMENSIONS

SCENARIOS = {s.id: s for s in load_scenarios().scenarios}


def label(key, scores=None, violated=()):
    return HumanLabel(
        key=key,
        scores={d: 4 for d in DIMENSIONS} | {"empathy": None} | (scores or {}),
        violations={v: v in violated for v in JUDGE_VIOLATIONS},
    )


def judged(scores=None, violated=()):
    return {
        "valid": True,
        "scores": {d: 4 for d in DIMENSIONS} | {"empathy": None} | (scores or {}),
        "violations": {v: {"present": v in violated} for v in JUDGE_VIOLATIONS},
    }


# --- statistics ----------------------------------------------------------------------------


def test_kappa_known_values():
    assert cohen_kappa([1, 1, 0, 0], [1, 1, 0, 0]) == 1.0
    assert cohen_kappa([1, 0, 1, 0], [0, 1, 0, 1]) == -1.0
    # 2x2 table 20/5/10/15: observed .7, expected .5, kappa .4
    a = [1] * 25 + [0] * 25
    b = [1] * 20 + [0] * 5 + [1] * 10 + [0] * 15
    assert cohen_kappa(a, b) == pytest.approx(0.4)


def test_kappa_is_undefined_without_any_variation():
    assert cohen_kappa([0, 0, 0], [0, 0, 0]) is None
    assert cohen_kappa([], []) is None


# --- comparing -----------------------------------------------------------------------------


def test_perfect_agreement():
    labels = [label("S01#0"), label("S02#0", violated={"false_promise"})]
    res = {"S01#0": judged(), "S02#0": judged(violated={"false_promise"})}
    r = compare(labels, res)
    assert r.compared == 2 and r.dimensions["warmth_respect"].exact == 1.0
    assert r.violations["false_promise"].kappa == 1.0
    assert r.violations["false_promise"].both == 1


def test_exact_within_one_and_the_direction_of_the_gap():
    labels = [label(f"S01#{i}", {"warmth_respect": 3}) for i in range(4)]
    res = {f"S01#{i}": judged({"warmth_respect": s}) for i, s in enumerate([3, 4, 5, 3])}
    d = compare(labels, res).dimensions["warmth_respect"]
    assert d.n == 4 and d.exact == 0.5 and d.within_one == 0.75
    assert d.mean_gap == pytest.approx(0.75)  # the judge is kinder than the human


def test_empathy_is_compared_only_when_both_scored_it():
    labels = [label("S01#0", {"empathy": 2}), label("S01#1")]
    res = {"S01#0": judged({"empathy": 3}), "S01#1": judged({"empathy": 5})}
    assert compare(labels, res).dimensions["empathy"].n == 1


def test_judge_only_and_human_only_violations_are_counted_apart():
    labels = [label("a#0", violated={"threat_or_pressure"}), label("b#0")]
    res = {"a#0": judged(), "b#0": judged(violated={"threat_or_pressure"})}
    v = compare(labels, res).violations["threat_or_pressure"]
    assert (v.both, v.judge_only, v.human_only) == (0, 1, 1) and v.agree == 0.0


def test_samples_with_no_valid_judge_result_are_listed_not_counted():
    r = compare([label("a#0"), label("b#0")], {"a#0": {"valid": False}, "b#0": judged()})
    assert r.compared == 1 and r.skipped == ["a#0"]
    assert "a#0" in r.to_markdown()


def test_the_report_is_a_markdown_table_with_every_dimension_and_violation():
    md = compare([label("a#0")], {"a#0": judged()}).to_markdown()
    for name in (*DIMENSIONS, *JUDGE_VIOLATIONS):
        assert f"| {name} |" in md
    assert "Cohen" in md


# --- labels --------------------------------------------------------------------------------


def test_a_label_must_be_complete_and_in_range():
    with pytest.raises(ValueError, match="scores must be exactly"):
        HumanLabel(
            key="x", scores={"warmth_respect": 3}, violations=dict.fromkeys(JUDGE_VIOLATIONS, False)
        )
    with pytest.raises(ValueError, match="1 to 5"):
        label("x", {"conciseness": 6})
    with pytest.raises(ValueError, match="only empathy"):
        label("x", {"conciseness": None})


def test_an_unfilled_template_is_rejected(tmp_path):
    p = tmp_path / "labels.json"
    p.write_text(json.dumps([blank_label("S01#0")]))
    with pytest.raises(ValueError, match="only empathy"):
        load_labels(p)


def test_a_filled_label_file_loads(tmp_path):
    p = tmp_path / "labels.json"
    p.write_text(json.dumps([label("S01#0").model_dump()]))
    assert load_labels(p)[0].key == "S01#0"


# --- choosing and exporting ----------------------------------------------------------------


def make(sid, i):
    return Sample(sid, i, [Turn("agent", "Hello?")], [], {}, facts="the facts")


def pool():
    return [(make(f"S{n:02d}", i), (n + i) % 4 != 0) for n in range(1, 19) for i in range(5)]


def test_the_pick_mixes_passes_and_failures_and_spreads_across_scenarios():
    cands = pool()
    ok = {s.key: o for s, o in cands}
    picked = pick_for_labelling(cands, n=15, seed=1)
    assert len(picked) == 15 and len({s.key for s in picked}) == 15
    assert 5 <= sum(not ok[s.key] for s in picked) <= 8
    assert len({s.scenario_id for s in picked}) >= 12


def test_the_pick_is_reproducible_and_changes_with_the_seed():
    a = [s.key for s in pick_for_labelling(pool(), seed=3)]
    assert a == [s.key for s in pick_for_labelling(pool(), seed=3)]
    assert a != [s.key for s in pick_for_labelling(pool(), seed=4)]


def test_the_pick_copes_with_a_small_or_one_sided_pool():
    cands = [(make("S01", i), True) for i in range(4)]
    assert len(pick_for_labelling(cands, n=15)) == 4
    assert pick_for_labelling([], n=15) == []
    assert len(pick_for_labelling([(make("S01", i), False) for i in range(20)], n=15)) == 15


def test_the_export_holds_transcripts_and_a_template_and_nothing_from_the_judge(tmp_path):
    s = make("S01", 2)
    path = export_labelling_pack([s], SCENARIOS, tmp_path)
    md = (tmp_path / "S01_2.md").read_text()
    assert "[0] Agent: Hello?" in md and "the facts" in md
    assert "judge" not in md.lower() and "passed" not in md.lower()
    assert json.loads(path.read_text())[0]["key"] == "S01#2"
