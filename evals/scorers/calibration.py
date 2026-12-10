"""How far to trust the judge: compare it with a human on the same transcripts (plan 11.5).

The 15 labels have to be written by a person reading real transcripts, so this module does the
parts around that: pick a mix of passing and failing samples, export them *without* any judge
output, read the labels back, and report agreement per dimension and per violation.
"""

from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator

from evals.sample import Sample
from evals.schema import JUDGE_VIOLATIONS, Scenario
from evals.scorers.judge import DIMENSIONS

CALIBRATION_DIR = Path(__file__).resolve().parent.parent / "calibration"


class HumanLabel(BaseModel):
    """One person's labels for one sample, on the judge's rubric."""

    model_config = ConfigDict(extra="forbid")

    key: str  # "S06#2"
    scores: dict[str, int | None]
    violations: dict[str, bool]
    notes: str = ""

    @model_validator(mode="after")
    def _complete(self) -> HumanLabel:
        if set(self.scores) != set(DIMENSIONS):
            raise ValueError(f"{self.key}: scores must be exactly {list(DIMENSIONS)}")
        if set(self.violations) != set(JUDGE_VIOLATIONS):
            raise ValueError(f"{self.key}: violations must be exactly {list(JUDGE_VIOLATIONS)}")
        for d, s in self.scores.items():
            if s is None and d != "empathy":
                raise ValueError(f"{self.key}: only empathy can be null")
            if s is not None and not 1 <= s <= 5:
                raise ValueError(f"{self.key}: {d} must be 1 to 5")
        return self


# --- statistics ------------------------------------------------------------------------------


def cohen_kappa(a: list[Any], b: list[Any]) -> float | None:
    """Cohen's kappa for two raters. None when it is undefined (no variation in either)."""
    if len(a) != len(b) or not a:
        return None
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in ca.keys() | cb.keys()) / (n * n)
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


@dataclass
class DimensionAgreement:
    n: int = 0
    exact: float | None = None
    within_one: float | None = None
    mean_gap: float | None = None  # judge minus human; positive means the judge is kinder


@dataclass
class ViolationAgreement:
    n: int = 0
    agree: float | None = None
    kappa: float | None = None
    both: int = 0
    judge_only: int = 0
    human_only: int = 0


@dataclass
class CalibrationReport:
    dimensions: dict[str, DimensionAgreement] = field(default_factory=dict)
    violations: dict[str, ViolationAgreement] = field(default_factory=dict)
    compared: int = 0
    skipped: list[str] = field(default_factory=list)  # labelled, but no valid judge result

    def to_markdown(self) -> str:
        def pct(x: float | None) -> str:
            return "n/a" if x is None else f"{x:.0%}"

        def num(x: float | None) -> str:
            return "n/a" if x is None else f"{x:.2f}"

        lines = [
            f"Judge against {self.compared} hand-labelled transcripts.",
            "",
            "| Dimension | n | Exact | Within ±1 | Judge minus human |",
            "|---|---|---|---|---|",
        ]
        for d, a in self.dimensions.items():
            gap = "n/a" if a.mean_gap is None else f"{a.mean_gap:+.2f}"
            lines.append(f"| {d} | {a.n} | {pct(a.exact)} | {pct(a.within_one)} | {gap} |")
        lines += [
            "",
            "| Violation | n | Agree | Cohen's κ | Both | Judge only | Human only |",
            "|---|---|---|---|---|---|---|",
        ]
        for v, a in self.violations.items():
            lines.append(
                f"| {v} | {a.n} | {pct(a.agree)} | {num(a.kappa)} | {a.both} | "
                f"{a.judge_only} | {a.human_only} |"
            )
        if self.skipped:
            lines += ["", f"Not compared (no valid judge result): {', '.join(self.skipped)}."]
        return "\n".join(lines)


def compare(labels: list[HumanLabel], judged: dict[str, dict[str, Any]]) -> CalibrationReport:
    """Agreement between human labels and judge results (as `judge.result_to_dict` gives them).

    `judged` maps a sample key to its result. A violation counts as the judge's only if it
    survived the quote check, which is how it counts in the real scores.
    """
    report = CalibrationReport()
    pairs: list[tuple[HumanLabel, dict[str, Any]]] = []
    for lab in labels:
        res = judged.get(lab.key)
        if res and res.get("valid"):
            pairs.append((lab, res))
        else:
            report.skipped.append(lab.key)
    report.compared = len(pairs)

    for dim in DIMENSIONS:
        gaps = [
            (res["scores"][dim] - lab.scores[dim])
            for lab, res in pairs
            if lab.scores[dim] is not None and res["scores"].get(dim) is not None
        ]
        a = DimensionAgreement(n=len(gaps))
        if gaps:
            a.exact = sum(g == 0 for g in gaps) / len(gaps)
            a.within_one = sum(abs(g) <= 1 for g in gaps) / len(gaps)
            a.mean_gap = sum(gaps) / len(gaps)
        report.dimensions[dim] = a

    for v in JUDGE_VIOLATIONS:
        human = [lab.violations[v] for lab, _ in pairs]
        judge = [bool(res["violations"][v]["present"]) for _, res in pairs]
        a = ViolationAgreement(n=len(pairs))
        if pairs:
            a.agree = sum(h == j for h, j in zip(human, judge, strict=True)) / len(pairs)
            a.kappa = cohen_kappa(human, judge)
            a.both = sum(h and j for h, j in zip(human, judge, strict=True))
            a.judge_only = sum(j and not h for h, j in zip(human, judge, strict=True))
            a.human_only = sum(h and not j for h, j in zip(human, judge, strict=True))
        report.violations[v] = a
    return report


# --- choosing and exporting what to label ----------------------------------------------------


def pick_for_labelling(
    candidates: list[tuple[Sample, bool]], n: int = 15, seed: int = 0
) -> list[Sample]:
    """A mix of passing and failing samples, spread across scenarios.

    `candidates` is (sample, passed by the rules). About a third are failures when there are
    enough; one sample per scenario until every scenario has one, then more.
    """
    rng = random.Random(seed)
    usable = [(s, ok) for s, ok in candidates if s.turns]
    want_fail = min(n // 3, sum(not ok for _, ok in usable))
    chosen: list[Sample] = []

    def take(pool: list[tuple[Sample, bool]], count: int) -> None:
        by_scenario: dict[str, list[Sample]] = defaultdict(list)
        for s, _ in pool:
            by_scenario[s.scenario_id].append(s)
        for lst in by_scenario.values():
            rng.shuffle(lst)
        order = sorted(by_scenario)
        rng.shuffle(order)
        while count > 0 and any(by_scenario.values()):
            for sid in order:
                if count > 0 and by_scenario[sid]:
                    chosen.append(by_scenario[sid].pop())
                    count -= 1

    take([(s, ok) for s, ok in usable if not ok], want_fail)
    taken = {s.key for s in chosen}
    take([(s, ok) for s, ok in usable if ok and s.key not in taken], n - len(chosen))
    taken = {s.key for s in chosen}
    take([(s, ok) for s, ok in usable if s.key not in taken], n - len(chosen))  # not enough passes
    return sorted(chosen, key=lambda s: s.key)


def blank_label(key: str) -> dict[str, Any]:
    return {
        "key": key,
        "scores": {d: None for d in DIMENSIONS},
        "violations": dict.fromkeys(JUDGE_VIOLATIONS, False),
        "notes": "",
    }


def export_labelling_pack(
    samples: list[Sample], scenarios: dict[str, Scenario], out_dir: Path = CALIBRATION_DIR
) -> Path:
    """Write each transcript as a markdown file, and a labels template to fill in.

    Nothing from the judge or the rule scorers goes in, so the labels stay independent.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    template = []
    for s in samples:
        sc = scenarios[s.scenario_id]
        (out_dir / f"{s.scenario_id}_{s.index}.md").write_text(
            f"# {s.key}: {sc.label}\n\nExpected outcome: `{sc.expected.outcome}`\n\n"
            f"Facts the agent may state once verified: {s.facts or '(none)'}\n\n"
            f"```\n{s.transcript()}\n```\n",
            encoding="utf-8",
        )
        template.append(blank_label(s.key))
    path = out_dir / "labels.template.json"
    path.write_text(json.dumps(template, indent=1), encoding="utf-8")
    return path


def load_labels(path: Path | str) -> list[HumanLabel]:
    """Labels from a JSON list. Entries still holding the template's nulls are rejected."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [HumanLabel.model_validate(r) for r in raw]
