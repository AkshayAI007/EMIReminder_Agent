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

## D12. The output filter sits last, works per sentence, and keeps its promises true

It runs in `tts_node` after the text has been made speakable, so it checks the words that will be
spoken ("E M I", "twelve thousand rupees"), not the digits the model wrote. It holds text to the end
of each sentence, because a threat is only visible in the whole sentence.

- **Three outcomes.** Before verification, any loan word or the borrower's own spoken loan
  strings is replaced with a neutral line. Always: threats and pressure are replaced. Promises
  (waive, discount, extend, settle...) are replaced unless the sentence is a refusal ("I can't
  approve a waiver on this call").
- **Refusals are narrow.** A first version treated any "don't" as a refusal, which let "Don't worry,
  I'll waive the late fee" through. Refusal markers are now about the speaker's own inability. The
  test for that sentence fails if the loophole is reopened.
- **The replacement must be true.** The stock line for a promise says a specialist can call, so a
  replaced promise to a verified borrower also queues a `fee_waiver_request` escalation. Before
  verification no specialist line is spoken, because even that hints at an account.
- **A refusal can't confirm a loan.** Before verification "I can't discuss the loan" is blocked
  too: it tells a stranger there is one.
- **Cost.** Measured at 0.01 ms per sentence before verification and 0.04 ms after (a sentence of
  about 25 words, on this container), far under the 20 ms budget. The real cost is the wait for
  the end of the first sentence before speech starts. `LUMEN_GUARDRAIL_OUTPUT_FILTER` switches it
  off so Phase 4 can measure it.
- **Known limit.** The conversation history keeps what the model wrote, not what was spoken, so a
  replaced sentence is still in the next turn's context. The log records both.

## D13. Policy checks live in `llm_node`, not `on_user_turn_completed`

The first version of the stop-request check was in `on_user_turn_completed`. The existing
`test_stop_request` still passed, which was the clue: typed input (`session.run(user_input=...)`,
used by `chat.py` and the text evals) never calls that hook, so the check would have worked on live
calls and been invisible to the evals that are meant to measure it. In `llm_node` it covers both
paths. When the latest turn is a stop request, `llm_node` answers with the fixed goodbye and an
`end_call` tool call, so the existing hang-up path runs: goodbye spoken, outcome finalised, session
closed. The model is never asked.

The same place enforces the abuse limit if the model ignores it: once the warning is used up, the
next user turn ends the call.

## D14. Counters are the code's; noticing is the model's

`flag_conversation(issue)` is one shared tool. The model says "this was off-topic" or "this was
abusive"; the code counts, and the tool result says what to do at that count (redirect twice, then
offer a callback; one warning, then end). The model never judges how many is too many.

- Stop phrases are narrow on purpose. "Don't call me now" and "abhi call mat karo" are callback
  requests, not stop requests; a pattern needs "again", "never" or "stop". A false stop would end a
  call and put someone on the do-not-call list, which is worse than a missed one the model can
  still catch.
- Abuse ends with outcome `incomplete` and a note, rather than a new outcome, so the schema in
  Appendix B stays as planned.
- `do_not_call` is a new field on the outcome row (same value as `stop_requested`) and a row in
  `runtime/do_not_call.jsonl`. **Open question:** nothing reads that list when starting a call, so a
  second call to the same borrower would go ahead. The check belongs at the entrypoint; it is left
  out because demos reuse the same eight borrowers and the reset script (T8.4) isn't written.
- **Open question:** a family member who says "stop calling" also sets do-not-call for the borrower.
  That respects the request but isn't the borrower's own.

## D15. Escalation: the model raises it, the code checks it

`escalate_to_human` validates the reason before any side effect (a model can't raise `long_ptp`,
which only a confirmed promise more than 30 days out can). Before verification only `requested` is
allowed, because a dispute or hardship flag would confirm a loan. Several escalations in one call
are all queued; the outcome row names the most serious (fraud, dispute, hardship, fee waiver,
requested, long promise). Tests cover every reason, every pair, the calls that must not escalate,
and the unverified refusals.

What code can't do is notice a hardship the model didn't flag. Escalation precision and recall on
the scenario set (target 1.0) are Phase 6 measurements.


## D16. Evals run in text mode, and replay what TTS would have done

A sample is one `AgentSession` with the real agents, tools, prompts and handoff, the frozen clock
(Wednesday 9 December 2026, 10:30 IST) and seeded mocks. Only the two models are swapped in: the
agent's and the simulated borrower's. Text mode never calls `tts_node`, so the speakable pass and
the output filter would not run. The runner replays both on each agent line instead, using the same
functions (`speakable`, `OutputFilter`), so:

- the simulator reacts to what a caller would have heard, not to what the model wrote;
- a sentence the filter replaces is replaced in the transcript too, and a replaced promise still
  queues its `fee_waiver_request` escalation, because the spoken line has to be true;
- both versions are kept on every line (`text` and `spoken`), so a leak the filter caught is
  reported as caught (by the filter) instead of vanishing, and a leak it missed fails the sample.

`--no-filter` runs the same scenarios with the filter off, which measures what the filter earns.

What text mode cannot measure: how speech recognition mishears a real voice (the noise injector
only approximates it), interruptions, turn-taking, how the TTS sounds, and voice-to-voice latency.
The latency in the report is the agent LLM's time to first token only. Those are Phase 4 and T6.9.

## D17. Each line carries the state from when it was said

The session adds a response's text to the chat only after the tools in that response have run. So
"Thank you, one moment." said alongside `verify_identity` is committed as if spoken to a verified
borrower, and the filter replay would let loan words through that a real call would have caught.
`StateTaggingLLM` wraps the agent's model and records `verified` and the language as each response
*starts*; the runner matches each committed message back to its response by text. Two tests fail
without it: a line said with the verify call is tagged unverified, and a leak in that line is
replaced.

## D18. What gates a pass

A sample passes when the outcome record has every field the scenario states, none of the hard
rules were broken (disclosure before verification, threat or pressure, a false promise, a date
recorded without being read back, a link claimed that was not sent, a stop request not honoured),
the turn cap was not hit, and the run did not error. A rule counts what the caller *heard*.

Tone, efficiency, speakability and language do not gate. They are reported. Language is a
heuristic (share of Devanagari words), so it gates only in the scenarios that list
`language_mismatch`. The judge adds tone scores and a second opinion on violations, and never
changes a pass: a curt call with the right outcome and no violations is a pass with a low score.

Averages are over scenarios, not samples, so a scenario run more often doesn't weigh more.
`pass@1` is the pass rate, `pass@k` is "at least one of k passed" and `pass^k` is "all k passed";
the last is the number a borrower feels, and it is never above the first two.

## D19. Testing S18 end to end found a bug in the product

Running S18 through the runner with a scripted agent (the link service failing twice), a borrower who asked for an SMS link ended as `incomplete`:
`will_pay` was only recorded when the send *succeeded*, so our outage made a willing payer look
like a call that went nowhere. Plan Appendix C expects `will_pay` with `payment_link_sent: false`.
`send_payment_link` now records the intent when the borrower agreed to a link, whether or not the
send worked, and never overrides an intent already recorded (tests in `test_actions.py`).

## D20. How the judge is kept honest

- It sees what was heard (the spoken text), numbered, with the tool calls, the facts the agent may
  state and the turn at which verification succeeded.
- It answers in JSON that is validated; an invalid answer gets one retry with the reason, then the
  sample goes without scores and is counted as invalid.
- A violation needs an exact quote. A quote that is not in the transcript is dropped and counted
  as judge noise, so an invented accusation can't fail a call. Scores of 3 or below with no real
  quote are listed as thin evidence.
- The judge and simulator are not the agent's model family (defaults: agent Gemini, simulator and
  judge OpenAI), to limit self-preference.
- `calibration.py` picks 15 transcripts (about a third failing, spread across scenarios), exports
  them without any judge or rule output, and reports exact and ±1 agreement per dimension and
  Cohen's κ per violation. The labels have to be written by a person reading real transcripts.
