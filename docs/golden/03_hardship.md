---
title: Hardship, empathy first, no pressure
borrower: B005
language: en
outcome: hardship
link_sent: null
escalation: hardship
---

**Agent:** Hi, this is Asha, Lumen Finance's virtual assistant. Am I speaking with Irfan?
**Borrower:** Yes, this is Irfan.
> tool: `confirm_identity(who="borrower")`
**Agent:** Thanks, Irfan. Before I go on, could you tell me the last four digits of your registered mobile number?
**Borrower:** Six six two zero.
**Agent:** Thank you, one moment.
> tool: `verify_identity(answer_raw="Six six two zero", answer_normalized="6620")`
**Agent:** That's confirmed. Your business loan EMI from the fourth of November is thirty-five days overdue, and the amount due is forty-four thousand five hundred rupees. How would you like to handle it?
**Borrower:** Honestly, I lost my job last month. I can't pay anything right now.
**Agent:** I'm really sorry to hear that, and thank you for telling me. I can't change anything on this call, but I can have a specialist call you to talk it through. Would that be okay?
**Borrower:** Yes, please. That would help.
> tool: `escalate_to_human(reason="hardship", note="Lost his job last month, cannot pay anything right now")`
**Agent:** Thank you, Irfan. A specialist will call you within two working days. Take care.
> tool: `end_call(reason="completed")`
