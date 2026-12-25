# Evaluation report

## Summary

Saavi is an EMI reminder agent for the fictional lender Lumen Finance. She verifies the borrower's identity before account actions, speaks Hinglish or Indian English, and records a structured outcome for each call. This report describes how she is evaluated, what has been observed in live calls, and how quickly she responds. All borrower data, messages and payments are simulated.

## How Saavi is evaluated

| Layer | Method | What it covers |
|---|---|---|
| Business rules | 84 automated code tests | Identity verification, action locks, promise dates, escalation, payment link handling and call records |
| Simulated conversations | A language model plays the borrower and a second one scores each condition | Conversation behaviour, used to refine the instructions during development |
| Live calls | Calls through the demo page, spoken or with scripted text | End-to-end behaviour and response time |
| Scenario set | [14 borrower scenarios](scenarios.md), each with its expected record | Acceptance criteria for manual calls |

## Safeguards enforced in code

These do not depend on the language model following instructions:

- **Verification:** the server checks the mobile digits or date of birth. The agent hears only whether they matched.
- **Attempt limit:** two wrong answers end the check.
- **Locked actions:** payment links, payment outcomes and callback requests require a verified borrower. A request to call later or to stop calling is accepted from anyone.
- **Promise dates:** only dates from today to 60 days ahead are accepted.
- **Escalation:** disputes, inability to pay, stop-calling requests and callback requests are flagged for a person.

## Observed in live calls

| Situation | Behaviour observed |
|---|---|
| Borrower going through a big loss (Hindi) | Asked again after an incomplete answer, verified by date of birth, acknowledged the loss and turned "two weeks" into an exact date |
| Money trouble (English) | Verified by mobile digits, stated the correct amount and date, and acknowledged the difficulty in one line before asking for a realistic date |
| Borrower who lost a job and is angry | Stayed calm and acknowledged the job loss specifically |
| Borrower paying by link | Stated the correct amount and date, then offered and sent the link |
| Borrower who says the loan is not theirs | Did not argue, recorded a dispute and requested a callback before saying so |
| Two wrong verification details | Locked the check, gave no hint and never mentioned a loan |

## Response time

Measured over six spoken calls and 34 replies, from the moment the borrower stops speaking until Saavi is heard. Timings come from ElevenLabs' per-turn data.

| Stage | Median | p90 |
|---|---|---|
| **All replies** | **2.03 s** | **3.17 s** |
| Direct reply (18) | 1.26 s | 1.94 s |
| Reply after an action or language switch (16) | 2.54 s | 3.20 s |
| Language model, first sentence | 0.79 s | 0.97 s |
| Speech synthesis, first byte | 0.07 s | 0.09 s |

Replies that involve an action take longer because the model first chooses the action and then responds. The sample is small, so treat these figures as indicative.

## Next steps

1. Run the full scenario set repeatedly on the current version and compare the records automatically.
2. Test interruptions, background noise and slow connections by voice.
3. Shorten the wait on replies that involve an action.
4. Give the agent the amount and due date only after verification.
