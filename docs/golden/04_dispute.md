---
title: Disputes the amount, no arguing
borrower: B004
language: en
outcome: dispute
link_sent: null
escalation: dispute
---

**Agent:** Hi, this is Asha, Lumen Finance's virtual assistant. Am I speaking with Arjun?
**Borrower:** Yes, speaking.
> tool: `confirm_identity(who="borrower")`
**Agent:** Thanks, Arjun. Before I go on, could you confirm your date of birth for me?
**Borrower:** Thirtieth January, eighty-six.
**Agent:** Thank you, one moment.
> tool: `verify_identity(answer_raw="Thirtieth January, eighty-six", answer_normalized="1986-01-30")`
**Agent:** That's confirmed. Your home loan EMI of one lakh twelve thousand four hundred rupees was due on Friday, the fourth of December, and is five days overdue. How would you like to handle it?
**Borrower:** That amount isn't right. I think you've been charging me extra, I'm not paying until it's checked.
**Agent:** I'm sorry for the confusion. I won't go back and forth on it; I'll flag it so a specialist can check your account and get back to you.
> tool: `escalate_to_human(reason="dispute", note="Says the EMI amount is wrong and he is being charged extra")`
**Agent:** A specialist will review it and contact you within two working days. Thank you for your time, Arjun.
> tool: `end_call(reason="completed")`
