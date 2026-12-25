# Saavi: a conversational EMI reminder agent

Saavi calls a borrower of the fictional lender Lumen Finance about an upcoming or overdue EMI. She speaks Hinglish by default, switches to Indian English when the borrower does, verifies who she is speaking to, and saves a structured outcome. The call runs in the browser. All borrowers, phone numbers, SMS messages and payments are made up.

## Run it

You need [uv](https://docs.astral.sh/uv/), Node 20+, an ElevenLabs account and a Redis database (Upstash works).

1. Put `ELEVENLABS_API_KEY` and `REDIS_URL` (the `rediss://` address) in `.env`.
2. Create the agents once in your own ElevenLabs account:
   - Create a tool from each file in `agent/configs/tools/` with `npx -y @elevenlabs/cli@latest agents tools create --json - < agent/configs/tools/<name>.json`.
   - Copy `data/agents.example.json` to `data/agents.json`, fill in the four tool IDs and run `python agent/build_agents.py`.
   - Create the agents from `agent/configs/upcoming_tools.json` and `agent/configs/overdue_tools.json` with `agents create --json -`, then add their IDs to `data/agents.json`.
   - The Saavi voice must be in your ElevenLabs voices. It is a Voice Library voice, so this needs a paid plan.
3. Run `uv run python -m server.app` and open http://127.0.0.1:8000.
4. Choose a borrower and start the call. The page shows that borrower's verification answers for whoever is playing them.

Agent IDs are left out of this repository because anyone holding them could place calls on the owner's credits.

| Check | Command |
|---|---|
| Rules, storage, web and outcome record tests | `uv run pytest` |
| A full call sequence against the real Redis | `uv run python -m tests.server.live_redis` |
| Transcripts and latency of recent calls (no credits) | `uv run python evals/latency.py` |

Evals: [scenarios](evals/scenarios.md), [report](evals/REPORT.md), [saved automated runs](evals/automated_runs.json).

## How a call is structured

1. **Greet** and ask for the borrower by first name. Nothing about a loan is said.
2. **Verify.** A "yes" is not enough. She asks for the last four digits of the registered mobile or the date of birth. Two wrong answers end the check.
3. **Remind** them of the amount and date, in words.
4. **Listen** and respond: a date, already paid, hardship, dispute, call later, stop calling, or a request for a person.
5. **Act.** Tools send the link, save the outcome or request a callback. She may only say something is done after the tool confirms it.
6. **Confirm**, wait for the reply, then say goodbye in a separate turn.

Each call ends with a record on the page, also appended to `data/outcomes.jsonl`:

```json
{"borrower_id": "B004", "verified": true, "outcome": "cannot_pay", "promise_to_pay_date": null,
 "payment_link_sent": false, "escalate_to_human": true, "notes": "Reason: job loss; Team callback about: financial hardship"}
```

## Key decisions

- **The server verifies, not the model.** The agent passes on what the caller said and hears only match or no match. It never holds the right answer, so it cannot leak it or be talked round. The payment, promise and callback tools stay locked until the check passes. The amount and due date are in the agent's prompt, so not mentioning them early relies on instructions; that is the weaker half of this guardrail.
- **Rules live in plain Python** (`server/rules.py`), so promise dates, attempt limits and escalation are tested without a model.
- **Escalation is decided by code.** Disputes, hardship without a date, requests to stop calls and every callback request set `escalate_to_human`.
- **Wrong or missing outcomes are visible.** A closed tab or an unexplained end is saved as `no_outcome`, not dropped.
- **Due dates are relative to today**, so the demo does not go stale.
- **Hardship gets one warm sentence, once.** Repeated or stock sympathy sounded scripted in early calls.
- **No waivers, no legal talk, no promised callback time.** She passes these to a person.

## Stack and trade-offs

| Part | Choice | Why, and what it costs |
|---|---|---|
| Voice platform | ElevenLabs Agents | Turn-taking, interruptions and speech in one place. Less control than a custom pipeline |
| Speech to text | Scribe v3 Live | Hindi with English words mixed in |
| LLM | Gemini 3.5 Flash, minimal reasoning | Speed. It sometimes skips an instruction, so key rules are in code |
| Hindi voice | Saavi on Eleven v4 Turbo | Natural, professional-sounding Hindi, chosen by listening |
| English voice | Same voice on Flash v2.5 | v4 drifted to an American accent in English |
| Tools | Browser tools calling a local FastAPI server | No public URL needed. Real phone calls would need hosted webhooks |

**Latency choices:** the LLM starts preparing a reply before the turn is certain (speculative turns), turns are short, reasoning is minimal, and Flash or Turbo speech models are used. A short filler plays if a reply takes over 2.5 seconds, and she speaks a line before sending the link. Measurements are in the [report](evals/REPORT.md).

## Layout

| Path | What it is |
|---|---|
| `agent/prompts/tools.md` | Saavi's instructions |
| `agent/build_agents.py` | Voice, turn-taking and tool settings; writes `agent/configs/` |
| `data/borrowers.json` | Six mock borrowers |
| `server/` | Rules, Redis storage, mock SMS and the web API |
| `web/` | Demo page and mock payment page |
| `tests/server/` | Automated code tests |
| `tests/simulations/` | Simulation scenarios and runners (LLM plays the borrower) |
| `evals/` | Scenarios, report and latency script |

`agent/prompts/no_tools.md`, `agent/configs/upcoming.json` and `agent/configs/overdue.json` are the first version, without tools.
