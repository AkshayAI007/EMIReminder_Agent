# Eval report

**Short version:** conversations mostly hold up, but there are known gaps. The automated runs are from before the identity check and six-borrower data were added, so they do not prove the current version. The current version has had code tests and a small number of live calls.

## What was run

| Layer | How | Result |
|---|---|---|
| Code rules | 81 tests on verification, locks, dates, escalation and records | 81 passed |
| Automated conversations | An LLM played the borrower, an LLM judge scored each condition; 28 scenarios, 44 runs, mocked tools | 34 passed, 5 failed, 5 did not run (credits ran out) |
| Live calls | A person or scripted text through the demo page | See below |

Only some scenarios were repeated, so per-scenario pass rates are weak evidence. Every transcript and judge note is in [automated_runs.json](automated_runs.json). The [current scenario set](scenarios.md) is written for manual calls and gives the expected record for each. Repeated automated runs of that set have **not** been done.

## Metrics and how far to trust them

| Metric | Scored by | Trust |
|---|---|---|
| Verification before disclosure | Code test for tool locks; listening for speech | High for tools, medium for speech |
| Outcome and promise date | Compare the saved record with the expected one | High |
| Guardrail violations | LLM judge, then reading the transcript | Medium |
| Tone | Listening | Medium: one listener |
| Latency | ElevenLabs per-turn timings | High for timing, small sample |

The LLM judge needs checking. On reading its five failures, two were judge mistakes: it marked a correct date (7 January 2027) as wrong, and failed a call while explaining that the condition was met.

## Latency

Two spoken calls, 19 turns, from the customer stopping to Saavi being heard:

| | Median | p90 |
|---|---|---|
| **Total wait** | **1.38 s** | **7.06 s** |
| LLM first sentence | 0.75 s | 0.92 s |
| Speech synthesis first byte | 0.07 s | 0.10 s |

The median is acceptable and the slow tail is not. The model and voice are steady, so the long waits come from elsewhere in the turn. We have not yet separated turns where the customer was silent or hesitating from true delays.

## Real failures and what changed

1. **She claimed a callback that was never arranged.** She told the customer a colleague would call without using the tool. *Change:* the callback tool must succeed before she may say it, and the prompt repeats this for each topic. Not seen in later runs.
2. **She gave in after a failed save.** When the customer insisted, she said the date was noted although saving had failed. *Change:* the tool's failure message now states that it stays not done for the rest of the call. The one later run passed; its repeat did not run.
3. **She missed the switch to English** when the first reply was English, because the identity tool crowded it out. *Change:* a "language comes first" rule. The four how-to-pay-in-English runs then passed.
4. **Two wording slips:** she asked "Is there anything else about this EMI?" and told a customer who said he had paid that the matter was "clear". *Change:* both are now ruled out in the prompt. **Not yet retested.**

## Live calls on the current identity check

| Call | What happened | Record |
|---|---|---|
| Hindi, going through a big loss | Borrower gave one digit; she said so and asked again, accepted the date of birth, responded to the loss, and turned "two weeks" into 7 January | verified, `promise_to_pay`, 2027-01-07: correct |
| English, money trouble (scripted text) | English greeting, verified by digits, amount and date correct, one warm line then a realistic date. Stopped there | verified: correct so far |
| Hindi, overdue (scripted text) | Verified by digits, correct overdue amount and date. Stopped there | verified: correct so far |

In the Hindi call, one customer remark after her goodbye led to a second goodbye.

## What to fix next

1. Run all 14 scenarios at least three times on the current version, and compare records automatically.
2. Find the cause of the slow 10% of turns.
3. Give the agent the amount and due date only after verification, instead of relying on instructions.
4. Test interruptions, background noise and a deliberately slow link by voice.
