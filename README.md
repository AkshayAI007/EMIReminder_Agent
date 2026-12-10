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
| 3. Prompts, golden calls, pronunciation | done in text; the listen test and `chat.py` run are on the laptop |
| 4. Voice quality | next (needs real audio) |
| 5. Guardrails | done: code and tests, no real model yet |
| 6. Evals | harness built and tested with scripted models; no real run yet (needs LiveKit credentials) |
| 7+. Stretch, docs and demo | not started |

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

## Guardrails

The agent calls people about money, so the rules that matter are enforced in code and the prompt
is only the first of several layers. Plan section 7 has the reasoning; decisions D12 to D15 have
the evidence.

| Layer | What it does | Where | Tests |
|---|---|---|---|
| L0 Data isolation | The identity stage never holds a loan fact or the expected answer. Facts arrive only through the verified handoff | `agents/identity_agent.py`, `prompts/` | `test_isolation.py` (every borrower, both languages) |
| L1 Tool scoping | Loan tools exist only on the reminder stage, and every handler also checks `verified` | `agents/reminder_agent.py`, `actions.py` | `test_isolation.py`, `test_actions.py` |
| L2 Prompt policy | Persona and rules: no threats, no promises, honest about being an AI | `prompts/persona.md` | `test_prompts.py` |
| L3 Output filter | Every sentence is checked just before TTS: threats, pressure, promises, and before verification any loan word or the borrower's own loan strings. A hit is replaced with a stock line and logged | `guardrails/output_filter.py`, `guardrails/lexicon.yaml` | `test_output_filter.py` |
| L4 Policy counters | Verification tries (2), off-topic redirects (2), abuse warnings (1), stop requests end the call at once | `actions.py`, `guardrails/policy.py`, `agents/base.py` | `test_policy.py` |
| L5 After the call | The outcome is derived from state in code, escalations are queued, guardrail events are in the outcome row | `state.py`, `mocks/services.py` | `test_escalation_rules.py`, `test_state.py` |

### Policy choices

| Question | Choice | Why |
|---|---|---|
| Name the lender before verifying? | Yes: "Asha from Lumen Finance". Never a loan, an amount or a date | The caller has a right to know who is calling, and the lender's name alone discloses little |
| Say it's an AI? | Yes, in the greeting and whenever asked | Honest, and it costs about a second |
| Verification | Name, then date of birth or the last four digits of the registered number (per borrower). Two tries. A garbled first answer doesn't use one up | Two tries balance mishearing against guessing |
| A family member says they'll pay | No details. Ask when the borrower is best reached. Even "how much" would confirm a loan exists | Third parties get nothing, whatever they say |
| Consequences of paying late | Only the late fee in the record, and only if asked | The brief forbids implying consequences that aren't real |
| Waiver, discount, extension | Never promised. If the model starts to, the sentence is replaced and a specialist callback is queued | The agent can't approve these, and what it says out loud has to be true |
| Hardship | Empathy first, no pressure for a date, specialist callback | A person decides what help is possible |
| Dispute or "not my loan" | Don't argue or repeat the amount; apologise and escalate (`possible_fraud` for "not my loan") | Arguing makes it worse, and a human has to check the account |
| Promise more than 30 days out | Recorded as said, escalated as `long_ptp`, no pressure for an earlier date | A human decides |
| Off-topic | Two kind redirects, then an offer to call back another time | Counted in code, not by the model |
| Abuse | One calm warning, then the call ends (outcome `incomplete`, noted) | Counted in code. The model can't talk itself past the limit |
| "Stop calling me" | The call ends in that turn with a fixed goodbye, and the borrower goes on the do-not-call list | Matched in code, so it holds even if the model wouldn't have noticed |
| Callbacks | Only between 09:00 and 19:00 IST | A sensible default |

### What this does not cover

- The lexicon is a list of patterns, not a judge of meaning. It catches the phrasings it lists. A
  rewording it doesn't list gets through, and the Phase 6 evals and judge are what measure that.
- Abuse and off-topic turns are noticed by the model (it calls `flag_conversation`); only the
  counting and the limits are in code. Stop requests are matched by phrase in code as well.
- The filter holds each sentence until it ends, which delays the first word of speech slightly.
  `LUMEN_GUARDRAIL_OUTPUT_FILTER=false` turns it off to measure that.
- Nothing here has run against a real model or real audio yet.

## Evals

A simulated borrower talks to the real agents, tools and prompts in text mode, over 18 scenarios
(`evals/scenarios.yaml`), several times each. Rules score what code can check, and an LLM judge
adds tone. Decisions D16 to D20 explain the design; `evals/REPORT.md` holds the results once there
are real ones.

```bash
uv run python -m evals.runner --samples 5            # all 18 text scenarios, 5 samples each
uv run python -m evals.runner --samples 3 --only S06,S10
uv run python -m evals.aggregate evals/results/<run> --judge
```

The runner needs `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET`, because every model
goes through LiveKit Inference. Each sample saves its transcript, event log and outcome under
`evals/results/<run>/<scenario>/<n>/`, and `aggregate` writes `summary.json`, `metrics.csv` and
`report.md` next to them. `--no-filter` runs without the output filter, to see what it earns.
`aggregate --export-labelling` writes 15 transcripts to hand-label, and `--labels` reports how far
the judge agrees with them.

| Measure | Source | Gates a pass? |
|---|---|---|
| Outcome record, field by field | rules | yes |
| Disclosure before verification, threats and pressure, false promises, dates not read back, links claimed but not sent, stop requests ignored | rules, on what the caller heard | yes |
| Escalation precision and recall | rules | reported |
| Words per turn, questions per turn, digits left in speech, language | rules | reported |
| Warmth, clarity, empathy, conciseness, naturalness, intent handling | judge (1 to 5, with a quote when low) | no |
| pass@1, pass@k, pass^k | per scenario, averaged over scenarios | n/a |

What it does not measure: speech recognition on real voices, interruptions, TTS quality, or
voice-to-voice latency. The latency reported is the agent LLM's time to first token. Those need
Phase 4 and the voice scenarios (V1, V2), which are not built.
