# EMIReminder_Agent

Outbound EMI reminder voice agent for the fictional lender Lumen Finance (take-home assignment).

- **Build plan:** [docs/PLAN.md](docs/PLAN.md) covers the stack, architecture, conversation design, state, tools, prompts, guardrails, data, evals and the section-wise task list.
- **Decision log:** [docs/decisions.md](docs/decisions.md) records choices and the evidence behind them.

## Status

| Phase | State |
|---|---|
| 0. Scaffold | done (spikes T0.2–T0.6 run on the laptop with a LiveKit Cloud project) |
| 1. Data, speech, mocks, telemetry | done |
| 2. Call state, tools, agents, entrypoint | done: whole calls tested with a scripted LLM |
| 3+. Prompt tuning, voice quality, guardrails, evals | next |

## Quickstart

Needs Python 3.11–3.13 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

```bash
uv run pytest -q
```

Print the dataset as the agent sees it, with the eval clock frozen:

```bash
LUMEN_NOW=2026-12-09T10:30:00+05:30 uv run python scripts/build_data.py
```

## Talking to the agent (laptop)

Copy `.env.example` to `.env` and add the LiveKit Cloud project's URL, key and secret. LiveKit Inference covers speech-to-text, the LLM and text-to-speech, so no other keys are needed.

Type to the agent (real prompts, tools and model, no audio):

```bash
uv run python scripts/chat.py B001
```

Voice, in the terminal. Download the VAD and turn-detector models once, then start the console; `LUMEN_BORROWER_ID` picks who is called:

```bash
uv run python -m lumen_agent.main download-files
```

```bash
LUMEN_BORROWER_ID=B001 uv run python -m lumen_agent.main console
```

Voice, in the browser. Start the worker, then open the link the second command prints:

```bash
uv run python -m lumen_agent.main dev
```

```bash
uv run python scripts/call.py B003
```

Each call writes its log to `runtime/calls/` and one row to `runtime/outcomes.jsonl`.
