# Saavi: agent tools and conversation state

Date: 24 December 2026. Status: awaiting approval.

## Goal

Give the Lumen Finance EMI reminder agent working tools in a browser demo:

1. When the customer wants to pay, "send" a payment link to their registered mobile number. The SMS and payment are simulated.
2. Track each call from start to end in Redis.

Done means: a person can hold a call on the demo page, ask for a link, see the SMS appear, complete the demo payment, and see every step recorded in Redis, including when the call is cut off.

**Not included:** real SMS, real payments, phone calls, a permanent database, staff login, and Saavi mentioning earlier calls.

## How it works

```
Demo page (browser) <--voice--> ElevenLabs agent
      |   ^
      |   '-- agent's tool calls run in the page (client tools)
      v
Backend on this computer (FastAPI, 127.0.0.1) --> Redis (Upstash)
```

ElevenLabs client tools run in the page and return their result to the agent. The page only forwards each call to the backend, which makes every decision. This needs no public URL.

For phone calls later, the same backend endpoints would be hosted publicly and the tools changed to webhook tools. The rules and Redis data would stay the same.

The tools work only on the demo page. The two approved agents stay unchanged, so their existing links keep working. The tools go on two new agents, "upcoming + tools" and "overdue + tools".

## Tools

All four new tools wait for a response. The page adds the conversation ID; the agent never supplies an ID, phone number or amount.

| Tool | Agent supplies | Backend does | Returns |
|---|---|---|---|
| `confirm_identity` | `result`: `confirmed`, `wrong_person`, `unavailable`, `not_verified`; for `confirmed`, `mobile_last4` or `date_of_birth`; optional `better_time` | Compares the detail with the customer record; a match unlocks the other tools | `ok`, `not_matched`, `not_verified`, or what is missing |
| `send_payment_link` | nothing | Creates one demo link for this call, for the loan's amount and registered number | `status`: `sent` or `already_sent`; last two digits of the number |
| `save_outcome` | `outcome`: `promise_to_pay`, `already_paid`, `dispute`, `cannot_pay`, `refused`; plus `payment_date`, `paid_on`, `paid_via` or `reason` where relevant | Validates and saves it | `ok`, or what is missing or invalid |
| `request_callback` | `topic`; optional `preferred_time` | Logs a callback request | `ok` |

`language_detection` and `end_call` stay as they are.

**Rules**

- `send_payment_link`, `save_outcome` and `request_callback` are refused until identity is confirmed.
- Saying "yes" is not enough (added 24 December at the user's request). The customer gives the last four digits of the registered mobile number or their date of birth. The backend does the matching and never tells the agent the right answer.
- Two mismatches lock the call as `not_verified`. A missing or incomplete detail is asked for again and does not count. The details given are never stored in Redis, only which kind matched and the number of attempts.
- `promise_to_pay` needs an exact date from today to 60 days ahead, in India time. `already_paid` accepts today or earlier.
- If the customer changes their mind, the latest outcome wins and the earlier one stays in the event list.
- A repeated callback on the same call adds the new topic to the existing request.
- No tool works after the call has ended.

## Conversation state

Stages: `started` -> `identity_confirmed` -> `outcome_saved` -> `ended`. A wrong or unavailable person goes from `started` straight to `ended`. A call can end from any stage.

Sending a link or requesting a callback is recorded as a fact on the call, not a stage, because either can happen before or after an outcome.

| Redis key | Type | Holds | Expires |
|---|---|---|---|
| `call:{conversation_id}` | hash | stage, loan ID, scenario, identity, outcome and its details, link status, callback, start and end times, end reason | 7 days |
| `call:{conversation_id}:events` | stream | every accepted and refused step, with time | 7 days |
| `loan:{loan_id}:calls` | list | conversation IDs, newest first | 90 days |
| `link:{token}` | hash | conversation ID, loan ID, amount, `created` or `paid` | 7 days |

Transcripts, full phone numbers and card details are never stored in Redis. Customer details come from a local sample file, `data/borrowers.json`.

**Start and end**

- The page registers the call as soon as it connects, before any tool can be used.
- When the call disconnects, the page reports it. If the tab is closed, the browser sends a final message as it closes.
- If neither arrives, a call with no end after five minutes is shown as `dropped`. Calls are limited to four minutes.
- A call that ends without an outcome is saved as `no_outcome`, unless a link was sent, a callback was requested, or the person was wrong, unavailable or not verified.

## Demo page

- **Call:** choose upcoming or overdue, start and end the call.
- **Phone:** the simulated SMS appears here, marked "Demo SMS". Its link opens a page marked "Demo payment" with one "Pay" button. It has no card, UPI or bank fields.
- **Live state:** current stage, outcome, link status, callback and the timed event list.

Payment can happen after the call ends. It marks the link `paid` and adds an event to the call.

## What Saavi says

- She asks for one registered detail and gets `ok` from `confirm_identity` before mentioning the loan. If the check fails or is declined, she closes without saying what the call is about.
- If the customer wants to pay now or asks how to pay, she offers the link and sends it when they agree. She does not push it on someone who has given a later date.
- She says the link was sent only after `sent` or `already_sent`. She mentions only the last two digits of the number.
- If the customer says the number is wrong, she does not accept a new one. She requests a callback.
- She still never says a payment was received.
- She calls `save_outcome` before confirming the outcome aloud, and `request_callback` before saying that she has asked the team to call.
- The existing tone, empathy, language and closing rules do not change.

## When something fails

| Problem | Result |
|---|---|
| Redis or backend unavailable before the call | The page shows the error and does not start the call |
| Failure during the call | The tool returns `failed`. Saavi says she could not do it just now and never claims success |
| Link request repeated | Same link returned, no second SMS |
| Missing or invalid date | The tool says what is wrong and Saavi asks again |
| Tool called too early | Refused, with the reason, and recorded as an event |

There is no silent fallback from Redis to memory. The backend stops with a clear message if Redis is not configured.

## Code layout

| Path | Purpose |
|---|---|
| `server/rules.py` | Stages, tool rules and date checks; no Redis or web code |
| `server/store.py` | All Redis reads and writes |
| `server/sms.py` | Simulated SMS sender; the one place to swap in a real provider |
| `server/app.py` | Web endpoints |
| `web/` | Demo page and demo payment page |
| `build_agents.py`, `prompt.md` | Extended to build the two new agents; the approved prompt is kept as a separate copy |

Python 3.13 with `uv`. The page uses the official `@elevenlabs/client` package. The Redis address goes in `.env`, which is already ignored by Git.

## Testing

1. **Rules and storage:** automated tests for every allowed and refused step, date limits, repeated links and dropped calls, using an in-memory test version of Redis.
2. **Real Redis:** one full call sequence against Upstash.
3. **Agent:** simulations with mocked tool results for pay now, promise then change of mind, wrong person, wrong number, tool failure and callback, plus the existing 20 scenarios rerun on the new agents.
4. **Voice:** a person must make a real call on the page, because simulations are text only.

## Needed from you

A free Upstash Redis database, with its connection address added to `.env` as `REDIS_URL`.
