# EMIReminder_Agent

Outbound EMI reminder voice agent for the fictional lender Lumen Finance (take-home assignment).

- **Build plan:** [docs/PLAN.md](docs/PLAN.md) covers the stack, architecture, conversation design, state, tools, prompts, guardrails, data, evals and the section-wise task list.
- **Decision log:** [docs/decisions.md](docs/decisions.md) records choices and the evidence behind them.

## Status

| Phase | State |
|---|---|
| 0. Scaffold | done (spikes T0.2–T0.6 need a LiveKit Cloud project) |
| 1. Data, speech, mocks, telemetry | done, 82 unit tests |
| 2+. Agent, voice tuning, guardrails, evals | next |

## Quickstart (no keys needed yet)

Needs Python 3.11–3.13 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

```bash
uv run pytest -q
```

Print the dataset as the agent will see it, with the eval clock frozen:

```bash
LUMEN_NOW=2026-12-09T10:30:00+05:30 uv run python scripts/build_data.py
```

For the voice agent itself, copy `.env.example` to `.env` and add the LiveKit Cloud project's URL, key and secret. LiveKit Inference covers speech-to-text, the LLM and text-to-speech, so no other model keys are needed.
