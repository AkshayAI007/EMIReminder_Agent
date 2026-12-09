# Decision log

Short records of choices made while building, with the evidence behind each. Spike results
(T0.4 latency, T0.5 TTS A/B, T0.6 framework checks) get added here as they run.

## D1. All models go through LiveKit Inference

**Decision.** STT, the agent LLM, TTS, the borrower simulator and the judge all run through
LiveKit Inference, billed to the one LiveKit Cloud project. No Anthropic, Deepgram or Cartesia
keys.

**Why.** One key pair instead of four vendor accounts, and swapping a model is a config change
(`LUMEN_AGENT_LLM=openai/gpt-5.4-mini`), which is what the latency spike needs.

**Cost of the choice.** Claude is not offered on LiveKit Inference, so the agent LLM is picked
from the models that are: `google/gemini-3.5-flash` (starting default), `openai/gpt-5.4-mini`,
`google/gemma-4-31b-it`, with `google/gemini-3.5-flash-lite` as a speed floor. The T0.4 spike
scores time to first token, tool-call correctness and Hindi output. If none passes the evals,
the fallback is Claude Haiku 5.5 through the Anthropic plugin with its own key.

**Simulator and judge** come from a different model family than the agent, to limit
"talking to itself" and self-preference bias.

## D2. `dateparser` rejected for promise and callback dates

**Test.** `dateparser 1.x`, `languages=["en", "hi"]`, `PREFER_DATES_FROM="future"`, clock frozen
at Wednesday 2026-12-09 10:30 IST.

| Borrower says | `dateparser` gives | Should be |
|---|---|---|
| "on the 1st" | 2027-01-09 (Sat) | 2027-01-01 |
| "the 15th" | 2026-12-15 | 2026-12-15 ✓ |
| "next Friday" | 2026-12-11 | ambiguous: many speakers mean 2026-12-18 |
| "this Friday" | 2026-12-11 | 2026-12-11 ✓ (but identical to "next Friday") |
| "day after tomorrow" | 2026-12-11 | 2026-12-11 ✓ |
| "परसों" (day after tomorrow) | **2026-12-07, in the past** | 2026-12-11 |
| "kal", "parso" (romanised Hindi) | nothing | 2026-12-10, 2026-12-11 |
| "agle mahine ki paanch tarikh" | nothing | 2027-01-05 |
| "end of the month" | nothing | 2026-12-31 (or ask) |

**Decision.** The LLM turns the borrower's words into an ISO date; its instructions carry
today's date and weekday. Code then validates it (past: rejected; more than 30 days out:
escalation flag) and returns the spoken date, and the agent always reads it back before the
promise is stored. `is_ambiguous_date_phrase` flags vague phrases ("next Friday", "kal",
"salary day") in the call log so evals can check that the agent confirmed them.

**Why not a parser plus the LLM.** A parser that is silently wrong on a third of real phrasings
adds a second opinion that is worse than the first. The read-back catches LLM mistakes; nothing
catches a parser mistake the LLM agrees with.

Dates of birth and spoken digits are different: the answer is checkable against the record, so
they use our own small parser (`speech/parse.py`), with English, Hindi and Hinglish tests.

## D3. Own Hindi number speller

`num2words` has no Hindi. Hindi 1–99 are irregular (२७ is सत्ताईस, not a rule), so the speller is
a 100-entry lookup plus सौ / हज़ार / लाख / करोड़. English uses `num2words(lang="en_IN")` for lakh
and crore, with its commas stripped so TTS doesn't pause mid-number.

## D4. Frozen clock for evals

`LUMEN_NOW=2026-12-09T10:30:00+05:30` (a Wednesday) freezes "today" for the data, the mocks and
the agent's instructions, so "next Friday" and "call me after six" resolve the same way on every
run. Seed dates are stored relative to now (`due_in_days`, `paid_days_ago`), so the live demo
never goes stale either.
