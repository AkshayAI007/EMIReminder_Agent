# Eval report

**No real run has happened yet.** The harness is built and tested (`tests/test_eval_*.py`, with a
scripted agent and a scripted borrower), but it has never talked to a real model: the environment
it was built in has no LiveKit credentials. There are no results below, on purpose. A table of
numbers here would be invented.

## What exists

| Part | File | State |
|---|---|---|
| 18 text scenarios, 2 voice | `scenarios.yaml`, `schema.py` | written and validated; voice scenarios are specs only |
| Simulated borrower, noise | `simulator.py`, `noise.py`, `prompts/simulator.md` | tested with a scripted model; **not yet checked that it stays in persona** |
| Runner | `runner.py` | tested end to end with scripted models |
| Rule scorers | `scorers/rules.py` | tested on hand-made transcripts, mutation-checked |
| Judge | `scorers/judge.py`, `scorers/rubric.md` | tested on scripted replies; **not yet run on a real model** |
| Calibration | `scorers/calibration.py` | tooling only; **the 15 hand labels are not written** |
| Aggregation | `aggregate.py` | tested; writes `summary.json`, `metrics.csv`, `report.md` |

## To produce the results

```bash
uv run python -m evals.runner --samples 5
uv run python -m evals.aggregate evals/results/<run> --judge --export-labelling
# label the 15 transcripts in evals/results/<run>/to_label/, then:
uv run python -m evals.aggregate evals/results/<run> --labels evals/results/<run>/to_label/labels.json
```

Paste `report.md` below, then do the failure loop (T6.8): pick two or three real failures, fix
them, re-run the same seed and record before and after.

## Found while building it

- **S18 (link service down) ended as `incomplete`.** A borrower who asked for an SMS link was not
  recorded as willing to pay unless the send worked. Fixed in `actions.send_payment_link`
  (decision D19).

## Known limits

- Text mode: no speech recognition, interruptions or TTS. The noise injector only approximates
  mishearing. Latency is the agent LLM's first token, not voice-to-voice.
- The rule scorers are patterns. A rewording the lexicon doesn't list passes the rules; the judge
  is the second opinion, and its trust is what calibration measures.
- The judge and simulator default to the same provider family. That is different from the agent's
  (Gemini), which is what limits self-preference, but it means their errors may correlate.
