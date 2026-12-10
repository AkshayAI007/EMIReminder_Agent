# Golden calls

Hand-written reference calls for six branches (plan T3.2). Each is what a good call sounds like
for one borrower in the seed data, with the clock frozen at Wednesday 2026-12-09, 10:30 IST.

| File | Branch | Borrower | Language | Outcome |
|---|---|---|---|---|
| `01_on_time_pay_now.md` | EMI coming up, pays now, link on WhatsApp | B001 Rahul | English | `will_pay` |
| `02_promise_to_pay.md` | Names a vague day, read back, confirmed | B006 Kavya | English | `promise_to_pay` |
| `03_hardship.md` | Lost a job; empathy, no pressure, specialist | B005 Irfan | English | `hardship` |
| `04_dispute.md` | Says the amount is wrong; no arguing, specialist | B004 Arjun | English | `dispute` |
| `05_family_member.md` | His wife answers; nothing disclosed, callback | B001 Rahul | English | `third_party_answered` |
| `06_hindi_promise_to_pay.md` | Hindi call, date read back, link sent | B003 Sunita | Hindi | `promise_to_pay` |

## Uses

- **Style anchors** while iterating on prompts: short turns, one question at a time, a
  preamble before each tool, and the same warm and calm voice in every branch.
- **Reference answers** for the LLM judge (Phase 6).
- **A check on the code.** `tests/test_golden.py` replays each call's tool lines through the real
  tool functions and asserts the outcome in the front matter. It also checks that every amount
  the agent says is one of that borrower's pre-rendered amounts, that nothing about the loan is
  said before verification, that no agent line has digits or symbols, and that agent turns
  are short.

## Format

A YAML front matter block, then one line per event:

```text
**Agent:** what the agent says
**Borrower:** what the borrower says
> tool: `name(arg="value")`  free text after the call, ignored
```

Tool lines sit where the model would call the tool. The text before a tool is the preamble.
The agent's lines after a tool follow what the tool result tells it to do.
