---
title: On time, pays now
borrower: B001
language: en
outcome: will_pay
link_sent: whatsapp
escalation: null
---

**Agent:** Hi, this is Asha, Lumen Finance's virtual assistant. Am I speaking with Rahul?
**Borrower:** Yeah, speaking.
> tool: `confirm_identity(who="borrower")`
**Agent:** Thanks, Rahul. Before I go on, could you confirm your date of birth for me?
**Borrower:** Fourteenth April, ninety.
**Agent:** Thank you, one moment.
> tool: `verify_identity(answer_raw="Fourteenth April, ninety", answer_normalized="1990-04-14")`
**Agent:** That's confirmed. Your personal loan EMI of twelve thousand five hundred rupees is due on Saturday, the twelfth of December. Are you all set for it?
**Borrower:** Yeah, I'll pay it. Can you send me the link?
**Agent:** Sure. Should I send it by SMS, or on WhatsApp?
**Borrower:** WhatsApp.
**Agent:** One moment, I'll send that now.
> tool: `send_payment_link(channel="whatsapp")`
**Agent:** Done, it's on its way and should arrive in a moment. Anything else I can help with?
**Borrower:** No, that's it.
**Agent:** Great, thanks Rahul. Have a good day!
> tool: `end_call(reason="completed")`
