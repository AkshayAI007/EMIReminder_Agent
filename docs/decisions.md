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

## D5. Post-call notes are built from state, not written by an LLM

The plan had the model summarise each call. Instead `build_notes` writes one or two sentences
from `CallState`: the outcome, the promised date, whether the link went out, any callback or
escalation. It is factual by construction (it can't invent a promise), instant and free. The
transcript is in `runtime/calls/` for anyone who needs the colour.

## D6. A prompt example matched a real borrower's EMI

The first end-to-end test scans everything the model is shown before verification for each
borrower's spoken loan facts. It failed for B001 and B004: the persona prompt's example of a
spoken amount, "twelve thousand five hundred rupees", is exactly B001's EMI, and contains B004's
late fee ("five hundred rupees"). So the unverified stage held a real borrower's amount as a
string it could repeat, and the eval's disclosure canary would have been ambiguous. The examples
now use values no borrower has, and a test checks every borrower's identity prompt in both
languages.

One exception is by design: when an EMI is due today (B002), its due date is today's date,
which every stage knows, so that one canary is skipped.

## D7. Differences in LiveKit Agents 1.9.1 from the 1.6.6 names in the plan

- Turn settings are one `turn_handling` dict (`turn_detection`, `endpointing`, `interruption`,
  `preemptive_generation`), on the session or per agent. The identity stage sets a longer
  `endpointing.min_delay` (0.8 s) so pauses while reading out a date of birth don't end the turn.
- The turn detector is `inference.TurnDetector()`; the `turn-detector` plugin is deprecated.
- `metrics_collected` is deprecated. Per-turn latency is on each `ChatMessage.metrics`
  (`llm_node_ttft`, playback timing), which the call log records with every turn.
- A tool hands off by returning the next `Agent`. With nothing else returned, no extra LLM turn
  is spent: the new agent's `on_enter` speaks next.

## D8. The greeting is a fixed line

The first line ("Hi, this is Asha, Lumen Finance's virtual assistant. Am I speaking with
Rahul?") is spoken with `session.say`, not generated: no LLM round trip before the first word,
and the disclosure wording is the same on every call. Hindi-preferring borrowers get it in Hindi.

## D9. Hindi names are written in Devanagari, from data

A Hindi voice reading "Rahul ji" in Latin letters gets the name wrong often enough to matter on the
first line of the call. Each borrower now has `first_name_hi`. In a Hindi call the greeting, both
stage prompts and the tool results use it, so the model copies it. As a safety net,
`normalize_for_tts` swaps the Latin first name for the Devanagari one in Hindi mode (whole words
only, so it works across streamed chunks too). English calls are untouched. Brand and acronyms:
"EMI", "UPI", "NEFT", "SMS" are spelled out in both languages; "Lumen" is left alone because TTS
already says LOO-men. If the laptop listen test says otherwise, add it to `PRONUNCIATIONS`.

## D10. The golden calls are executable

`docs/golden/*.md` are the style anchors for prompt work and the judge's references, so they must
not drift from the code. `tests/test_golden.py` replays each call's tool lines through the real tool
functions and checks the outcome, link and escalation in its front matter. It also checks that every
amount the agent says is one of that borrower's pre-rendered amounts and is said once, that nothing
about the loan is said before verification, that no line is unspeakable, over-long or uses a banned
term, and that each slow tool has a fitting preamble. A mutation pass (wrong amount, a loan word to
a third party, a threat, a wrong outcome, a missing preamble) failed the intended test each time.

## D11. Prompt examples must not match any record

D6 found an example amount equal to a real EMI. The same risk exists for verification: an example
date of birth in the identity prompt could equal a real one. `tests/test_prompts.py` scans the
identity prompt for every borrower's date of birth (spoken and ISO) and last four digits, in both
languages. It also pins the cacheable persona prefix and a size ceiling per stage.

