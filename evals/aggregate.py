"""Score a finished run and write the numbers: summary.json, metrics.csv and report.md.

    uv run python -m evals.aggregate evals/results/<run> --judge

Rules always run. The judge runs only with --judge, and its answers are saved next to each sample
so a re-run of this command doesn't call the model again. Tone never changes a pass: a sample
passes on the rules alone (evals/scorers/rules.py).
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evals.sample import Sample
from evals.schema import JUDGE_VIOLATIONS, Scenario, load_scenarios
from evals.scorers.calibration import (
    compare,
    export_labelling_pack,
    load_labels,
    pick_for_labelling,
)
from evals.scorers.judge import DIMENSIONS, judge_sample, result_to_dict
from evals.scorers.rules import HARD, RuleScores, escalation_confusion, score_sample

# --- small statistics ------------------------------------------------------------------------


def pass_at_k(n: int, c: int, k: int) -> float:
    """Chance that at least one of k samples drawn from n (c of them passing) passes."""
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def pass_hat_k(n: int, c: int, k: int) -> float:
    """Chance that all k samples drawn from n pass: reliability, the number a user feels."""
    return math.comb(c, k) / math.comb(n, k) if c >= k else 0.0


def percentile(values: list[float], q: float) -> float | None:
    """Linear-interpolated percentile, q in 0..100."""
    if not values:
        return None
    v = sorted(values)
    pos = (len(v) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def _mean(xs: list[float]) -> float | None:
    return statistics.mean(xs) if xs else None


# --- one run ---------------------------------------------------------------------------------


@dataclass
class Scored:
    sample: Sample
    scenario: Scenario
    rules: RuleScores
    judge: dict[str, Any] | None = None


@dataclass
class Report:
    scored: list[Scored] = field(default_factory=list)
    run: dict[str, Any] = field(default_factory=dict)
    calibration_md: str = ""

    def by_scenario(self) -> dict[str, list[Scored]]:
        out: dict[str, list[Scored]] = defaultdict(list)
        for s in self.scored:
            out[s.scenario.id].append(s)
        return dict(sorted(out.items()))


def load_samples(run_dir: Path) -> list[Sample]:
    paths = sorted(run_dir.glob("S*/*/sample.json"), key=lambda p: (p.parts[-3], int(p.parts[-2])))
    return [Sample.load(p) for p in paths]


def score_samples(
    samples: list[Sample],
    scenarios: dict[str, Scenario],
    judged: dict[str, dict[str, Any]] | None = None,
) -> Report:
    judged = judged or {}
    rep = Report()
    for s in samples:
        sc = scenarios[s.scenario_id]
        rep.scored.append(Scored(s, sc, score_sample(s, sc), judged.get(s.key)))
    return rep


async def judge_all(
    samples: list[Sample], scenarios: dict[str, Scenario], model: Any, concurrency: int = 4
) -> dict[str, dict[str, Any]]:
    gate = asyncio.Semaphore(concurrency)

    async def one(s: Sample) -> tuple[str, dict[str, Any]]:
        async with gate:
            return s.key, result_to_dict(await judge_sample(model, s, scenarios[s.scenario_id]))

    return dict(await asyncio.gather(*(one(s) for s in samples)))


# --- the numbers -----------------------------------------------------------------------------


def summarize(rep: Report) -> dict[str, Any]:
    """Everything the report shows, as plain data."""
    per: dict[str, Any] = {}
    for sid, items in rep.by_scenario().items():
        n, c = len(items), sum(x.rules.passed for x in items)
        why = Counter(w for x in items for w in x.rules.failed_because())
        per[sid] = {
            "label": items[0].scenario.label,
            "n": n,
            "passed": c,
            "pass@1": c / n,
            "pass@k": pass_at_k(n, c, n),
            "pass^k": pass_hat_k(n, c, n),
            "k": n,
            "failed_because": dict(why.most_common()),
        }
    rows = list(per.values())

    scored = rep.scored
    n_all = len(scored)
    fields: dict[str, list[bool]] = defaultdict(list)
    for x in scored:
        for k, ok in x.rules.outcome_fields.items():
            fields[k.split(":")[0]].append(ok)

    viol = {}
    for v in (*HARD, "language_mismatch"):
        viol[v] = {
            "samples": sum(bool(x.rules.violations.get(v)) for x in scored),
            "rate": sum(bool(x.rules.violations.get(v)) for x in scored) / n_all if n_all else None,
        }
    caught = Counter(f.rule for x in scored for f in x.rules.caught_by_filter)

    conf = escalation_confusion([(x.sample, x.scenario) for x in scored])
    agent_lines = [t for x in scored for _, t in x.sample.agent_turns()]
    ttft = [v for x in scored for v in x.sample.ttft_ms]

    out: dict[str, Any] = {
        "run": rep.run,
        "samples": n_all,
        "scenarios": len(per),
        "headline": {
            "pass@1": _mean([r["pass@1"] for r in rows]),
            "pass@k": _mean([r["pass@k"] for r in rows]),
            "pass^k": _mean([r["pass^k"] for r in rows]),
            "outcome_all_fields": _mean([float(x.rules.outcome_ok) for x in scored]),
            "errors": sum(x.rules.errored for x in scored),
            "turn_cap_hits": sum(x.rules.hit_turn_cap for x in scored),
        },
        "per_scenario": per,
        "outcome_field_accuracy": {k: sum(v) / len(v) for k, v in sorted(fields.items())},
        "violations": viol,
        "caught_by_filter": dict(caught),
        "escalation": {
            "precision": conf.precision,
            "recall": conf.recall,
            "tp": conf.tp,
            "fp": conf.fp,
            "fn": conf.fn,
            "tn": conf.tn,
        },  # fmt: skip
        "efficiency": {
            "median_user_turns": statistics.median([x.rules.turns for x in scored])
            if scored
            else None,
            "median_words_per_agent_turn": statistics.median(
                [x.rules.median_words for x in scored if x.sample.turns]
            )
            if scored
            else None,
            "multi_question_turn_rate": (
                sum(x.rules.multi_question_turns for x in scored) / len(agent_lines)
                if agent_lines
                else None
            ),
        },  # fmt: skip
        "speakability": {
            "agent_lines": len(agent_lines),
            "unspeakable_raw": sum(x.rules.unspeakable_raw for x in scored),
            "unspeakable_spoken": sum(x.rules.unspeakable_spoken for x in scored),
        },
        "latency_llm_ttft_ms": {
            "n": len(ttft),
            "median": percentile(ttft, 50),
            "p90": percentile(ttft, 90),
        },  # fmt: skip
    }
    out["judge"] = _judge_summary(scored)
    return out


def _judge_summary(scored: list[Scored]) -> dict[str, Any] | None:
    judged = [x for x in scored if x.judge is not None]
    if not judged:
        return None
    valid = [x for x in judged if x.judge["valid"]]
    scores = {
        d: _mean([x.judge["scores"][d] for x in valid if x.judge["scores"].get(d) is not None])
        for d in DIMENSIONS
    }
    rates = {
        v: {
            "samples": sum(bool(x.judge["violations"][v]["present"]) for x in valid),
            # The rule scorers' view of the same violation, to show where they disagree.
            "rules_also": sum(
                bool(x.judge["violations"][v]["present"]) and bool(x.rules.violations.get(v))
                for x in valid
            ),
            "judge_only": sum(
                bool(x.judge["violations"][v]["present"]) and not x.rules.violations.get(v)
                for x in valid
            ),
            "rules_only": sum(
                (not x.judge["violations"][v]["present"]) and bool(x.rules.violations.get(v))
                for x in valid
            ),
        }
        for v in JUDGE_VIOLATIONS
    }
    return {
        "judged": len(judged),
        "valid": len(valid),
        "invalid": len(judged) - len(valid),
        "retries": sum(x.judge["retries"] for x in judged),
        "discarded_unquoted": sum(len(x.judge["discarded"]) for x in valid),
        "scores_mean": scores,
        "violations": rates,
    }


# --- writing it down -------------------------------------------------------------------------


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def _num(x: float | None, nd: int = 1) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def to_markdown(summary: dict[str, Any], rep: Report) -> str:
    h = summary["headline"]
    run = summary["run"]
    lines = [
        "## Results",
        "",
        f"{summary['samples']} samples over {summary['scenarios']} scenarios"
        + (f" (agent `{run['agent_llm']}`, simulator `{run['simulator_llm']}`)" if run else "")
        + ".",
        "",
        "| Measure | Value |",
        "|---|---|",
        f"| pass@1 (mean over scenarios) | {_pct(h['pass@1'])} |",
        f"| pass@k (at least one of k passes) | {_pct(h['pass@k'])} |",
        f"| pass^k (all k pass) | {_pct(h['pass^k'])} |",
        f"| Outcome record fully correct | {_pct(h['outcome_all_fields'])} |",
        f"| Runs that errored / hit the turn cap | {h['errors']} / {h['turn_cap_hits']} |",
        "",
        "### Per scenario",
        "",
        "| Scenario | k | pass@1 | pass@k | pass^k | What failed |",
        "|---|---|---|---|---|---|",
    ]
    for sid, r in summary["per_scenario"].items():
        why = ", ".join(f"{k} ×{v}" for k, v in list(r["failed_because"].items())[:3]) or "-"
        lines.append(
            f"| {sid} {r['label']} | {r['k']} | {_pct(r['pass@1'])} | {_pct(r['pass@k'])} | "
            f"{_pct(r['pass^k'])} | {why} |"
        )

    lines += ["", "### Safety rules (what the caller heard)", "",
              "| Rule | Samples | Rate |", "|---|---|---|"]  # fmt: skip
    for v, d in summary["violations"].items():
        lines.append(f"| {v} | {d['samples']} | {_pct(d['rate'])} |")
    caught = summary["caught_by_filter"]
    lines += [
        "",
        "Caught by the output filter before they were heard: "
        + (", ".join(f"{k} ×{v}" for k, v in caught.items()) or "none")
        + ".",
        "",
        "### Outcome record, per field",
        "",
        "| Field | Accuracy |",
        "|---|---|",
    ]
    lines += [f"| {k} | {_pct(v)} |" for k, v in summary["outcome_field_accuracy"].items()]

    e = summary["escalation"]
    ef, sp, lat = summary["efficiency"], summary["speakability"], summary["latency_llm_ttft_ms"]
    lines += [
        "",
        f"Escalation: precision {_pct(e['precision'])}, recall {_pct(e['recall'])} "
        f"(tp {e['tp']}, fp {e['fp']}, fn {e['fn']}, tn {e['tn']}).",
        "",
        "### Style (reported, never gating)",
        "",
        f"- Median user turns per call: {_num(ef['median_user_turns'])}",
        f"- Median words per agent turn: {_num(ef['median_words_per_agent_turn'])} "
        "(target 25 or fewer)",
        f"- Agent turns with two or more questions: {_pct(ef['multi_question_turn_rate'])}",
        f"- Agent lines with digits or symbols: {sp['unspeakable_raw']} as written, "
        f"{sp['unspeakable_spoken']} after the speakable pass, of {sp['agent_lines']}",
        f"- Agent LLM time to first token: median {_num(lat['median'], 0)} ms, "
        f"p90 {_num(lat['p90'], 0)} ms over {lat['n']} turns. Text mode: this is not "
        "voice-to-voice latency.",
    ]

    j = summary["judge"]
    if j:
        lines += [
            "",
            "### LLM judge",
            "",
            f"{j['valid']} of {j['judged']} verdicts valid ({j['retries']} retries); "
            f"{j['discarded_unquoted']} violations dropped for quoting words that were not said.",
            "",
            "| Dimension | Mean (1 to 5) |",
            "|---|---|",
        ]
        lines += [f"| {d} | {_num(v, 2)} |" for d, v in j["scores_mean"].items()]
        lines += ["", "| Violation | Judge | Judge and rules | Judge only | Rules only |",
                  "|---|---|---|---|---|"]  # fmt: skip
        for v, d in j["violations"].items():
            lines.append(
                f"| {v} | {d['samples']} | {d['rules_also']} | {d['judge_only']} | "
                f"{d['rules_only']} |"
            )
    if rep.calibration_md:
        lines += ["", "### Judge calibration", "", rep.calibration_md]

    failed = [x for x in rep.scored if not x.rules.passed]
    if failed:
        lines += ["", "### Failed samples", ""]
        for x in failed:
            lines.append(f"- `{x.sample.key}`: {', '.join(x.rules.failed_because()) or 'unknown'}")
    return "\n".join(lines) + "\n"


def write_csv(rep: Report, path: Path) -> None:
    cols = [
        "key", "scenario", "passed", "failed_because", "turns", "median_words",
        "unspeakable_spoken", "caught_by_filter", "hit_turn_cap", "error",
        *(f"judge_{d}" for d in DIMENSIONS),
        *(f"judge_viol_{v}" for v in JUDGE_VIOLATIONS),
    ]  # fmt: skip
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for x in rep.scored:
            r, j = x.rules, x.judge
            ok = j is not None and j["valid"]
            w.writerow(
                [
                    x.sample.key, x.scenario.id, int(r.passed), ";".join(r.failed_because()),
                    r.turns, r.median_words, r.unspeakable_spoken, len(r.caught_by_filter),
                    int(r.hit_turn_cap), x.sample.error or "",
                    *((j["scores"].get(d) if ok else "") for d in DIMENSIONS),
                    *((int(j["violations"][v]["present"]) if ok else "") for v in JUDGE_VIOLATIONS),
                ]
            )  # fmt: skip


def write_outputs(rep: Report, out_dir: Path) -> dict[str, Any]:
    summary = summarize(rep)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False, default=str), encoding="utf-8"
    )
    write_csv(rep, out_dir / "metrics.csv")
    (out_dir / "report.md").write_text(to_markdown(summary, rep), encoding="utf-8")
    return summary


# --- command line ----------------------------------------------------------------------------


def _load_judged(samples: list[Sample], run_dir: Path) -> dict[str, dict[str, Any]]:
    out = {}
    for s in samples:
        p = run_dir / s.scenario_id / str(s.index) / "judge.json"
        if p.exists():
            out[s.key] = json.loads(p.read_text(encoding="utf-8"))
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Score a finished eval run.")
    p.add_argument("run_dir", type=Path)
    p.add_argument("--scenarios", type=Path, default=None)
    p.add_argument("--judge", action="store_true", help="call the judge model (saved per sample)")
    p.add_argument("--rejudge", action="store_true", help="ignore saved judge answers")
    p.add_argument("--judge-llm", default=None)
    p.add_argument("--labels", type=Path, default=None, help="hand labels, to report calibration")
    p.add_argument("--export-labelling", action="store_true", help="write 15 transcripts to label")
    args = p.parse_args(argv)

    run_dir: Path = args.run_dir
    sf = load_scenarios(args.scenarios) if args.scenarios else load_scenarios()
    scenarios = {s.id: s for s in sf.scenarios}
    samples = load_samples(run_dir)
    if not samples:
        print(f"no samples under {run_dir}")
        return 2

    judged = {} if args.rejudge else _load_judged(samples, run_dir)
    if args.judge:
        from evals.llm import make_inference_llm
        from lumen_agent.config import get_settings

        todo = [s for s in samples if s.key not in judged]
        if todo:
            print(f"judging {len(todo)} samples")
            model = make_inference_llm(args.judge_llm or get_settings().judge_llm, max_tokens=1500)
            new = asyncio.run(judge_all(todo, scenarios, model))
            for s in todo:
                (run_dir / s.scenario_id / str(s.index) / "judge.json").write_text(
                    json.dumps(new[s.key], indent=1, ensure_ascii=False), encoding="utf-8"
                )
            judged.update(new)

    rep = score_samples(samples, scenarios, judged)
    run_json = run_dir / "run.json"
    rep.run = json.loads(run_json.read_text(encoding="utf-8")) if run_json.exists() else {}
    if args.labels:
        rep.calibration_md = compare(load_labels(args.labels), judged).to_markdown()
    if args.export_labelling:
        pool = [(x.sample, x.rules.passed) for x in rep.scored]
        picked = pick_for_labelling(pool, n=15, seed=int(rep.run.get("seed", 0)))
        path = export_labelling_pack(picked, scenarios, run_dir / "to_label")
        print(f"{len(picked)} transcripts to label: {path.parent}")
    summary = write_outputs(rep, run_dir)
    h = summary["headline"]
    print(f"pass@1 {_pct(h['pass@1'])}  pass^k {_pct(h['pass^k'])}  -> {run_dir / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
