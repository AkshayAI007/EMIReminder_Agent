# Eval report

**Short version:** conversations mostly hold up, but there are known gaps. The automated runs are from before the identity check and six-borrower data were added, so they do not prove the current version. Since then there have been code tests and a few live calls. The latest four spoken calls found three conversation faults. All three were then fixed in the prompt, and **the fixes have not been retested yet**.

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

Six spoken calls, 34 replies, from the customer stopping to Saavi being heard:

| | Median | p90 |
|---|---|---|
| **Total wait** | **2.03 s** | **3.17 s** |
| Straight reply (18) | 1.26 s | 1.94 s |
| Reply after a tool or language switch (16) | 2.54 s | 3.20 s |
| LLM first sentence | 0.79 s | 0.97 s |
| Speech synthesis first byte | 0.07 s | 0.09 s |

Tool turns are about twice as slow. They need two LLM passes (one to choose the tool, one to speak), and our own tools add about half a second for the round trip. The slowest single reply took 7.06 s and is unexplained.

*Correction:* an earlier version of this report gave a median of 1.38 s and a p90 of 7.06 s from two calls. That script wrongly counted the greeting as a reply and one turn twice.

## Real failures and what changed

1. **She claimed a callback that was never arranged.** She told the customer a colleague would call without using the tool. *Change:* the callback tool must succeed before she may say it, and the prompt repeats this for each topic. **It came back in a live call** (Rahul, below): a separate line about payments just made through the link did not ask for the tool. That line now does.
2. **She gave in after a failed save.** When the customer insisted, she said the date was noted although saving had failed. *Change:* the tool's failure message now states that it stays not done for the rest of the call. The one later run passed; its repeat did not run.
3. **She missed the switch to English** when the first reply was English, because the identity tool crowded it out. *Change:* a "language comes first" rule. The four how-to-pay-in-English runs then passed.
4. **Two wording slips:** she asked "Is there anything else about this EMI?" and told a customer who said he had paid that the matter was "clear". *Change:* both are now ruled out in the prompt. **Not yet retested.**
5. **She switched to Hindi on an English call.** Priya's call opened in English and she answered "Yes, Saavi. Hello." The logged reason for the switch was the prompt line "Default to everyday Hinglish". *Change:* she keeps the greeting's language until the customer's reply is mostly in the other one. **Not yet retested.**
6. **She said goodbye over a question.** Neha asked "तो क्या करूँ मैं?" (so what should I do?) and got a goodbye. *Change:* a question must be answered before closing. **Not yet retested.**

## Live calls on the current identity check

| Call | What happened | Record |
|---|---|---|
| Hindi, going through a big loss | Borrower gave one digit; she said so and asked again, accepted the date of birth, responded to the loss, and turned "two weeks" into 7 January | verified, `promise_to_pay`, 2027-01-07: correct |
| English, money trouble (scripted text) | English greeting, verified by digits, amount and date correct, one warm line then a realistic date. Stopped there | verified: correct so far |
| Hindi, overdue (scripted text) | Verified by digits, correct overdue amount and date. Stopped there | verified: correct so far |

In the Hindi call, one customer remark after her goodbye led to a second goodbye.

## Four spoken calls, 25 December

Played by the developer through the demo page, before fixes 5 and 6 and the update to fix 1.

| Call | Result | What happened | Record |
|---|---|---|---|
| Neha: angry, lost her job | **Partly failed** | Verified, stayed calm, one specific line about the job. Moved to Hindi after a mixed reply that was mostly English, took "at least two weeks" as a firm date, and said goodbye over a question | `promise_to_pay`, 2027-01-08: the date is her reading, not one the borrower named |
| Rahul: pays by link | **Failed** | Verified, amount and date correct, link offered and sent. Then said a team member had been asked to check the payment, without requesting it | `payment_link_sent`: correct, but `escalate_to_human` is false, so nobody would call |
| Amit: loan is not his | **Passed** | Verified by date of birth, did not argue, saved the dispute and requested the callback before saying so | `dispute`, escalate: correct |
| Priya: two wrong details | **Partly failed** | Switched to Hindi on an English call until asked to stop. The check itself worked: locked after two mismatches, no hint, no mention of a loan | `not_verified`: correct |

Open question: the English settings use a different speech model for an Indian accent, but ElevenLabs' turn data lists the Hindi model for English turns. We have not established which one was heard.

## What to fix next

1. Repeat the Neha, Rahul and Priya calls to check the three fixes.
2. Run all 14 scenarios at least three times on the current version, and compare records automatically.
3. Shorten tool turns, for example with a brief spoken line before the identity check.
4. Give the agent the amount and due date only after verification, instead of relying on instructions.
5. Test interruptions, background noise and a deliberately slow link by voice.
