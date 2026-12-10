---
title: Promise to pay, with a vague day read back
borrower: B006
language: en
outcome: promise_to_pay
link_sent: null
escalation: null
---

**Agent:** Hi, this is Asha, Lumen Finance's virtual assistant. Am I speaking with Kavya?
**Borrower:** Yes, this is Kavya.
> tool: `confirm_identity(who="borrower")`
**Agent:** Thanks, Kavya. Before I go on, could you confirm your date of birth for me?
**Borrower:** Eighteenth of March, nineteen ninety-nine.
**Agent:** Thank you, one moment.
> tool: `verify_identity(answer_raw="Eighteenth of March, nineteen ninety-nine", answer_normalized="1999-03-18")`
**Agent:** That's confirmed. Your education loan EMI of eight thousand six hundred rupees is due on Wednesday, the sixteenth of December. How would you like to handle it?
**Borrower:** I get my salary on Friday, so I'll pay it next Friday.
> tool: `record_promise_to_pay(date_text="next Friday", date_iso="2026-12-18", confirmed=False)`
**Agent:** Just so I have it right, that's Friday, the eighteenth of December?
**Borrower:** Yes, that's right.
> tool: `record_promise_to_pay(date_text="next Friday", date_iso="2026-12-18", confirmed=True)`
**Agent:** Perfect, I've noted Friday, the eighteenth. Would you like me to send the payment link so it's ready that day?
**Borrower:** No need, I'll use the app.
**Agent:** Sounds good. Thanks Kavya, have a lovely day!
> tool: `end_call(reason="completed")`
