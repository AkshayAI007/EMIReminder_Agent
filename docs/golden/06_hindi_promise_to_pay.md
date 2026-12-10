---
title: Hindi call, promise to pay, link on WhatsApp
borrower: B003
language: hi
outcome: promise_to_pay
link_sent: whatsapp
escalation: null
---

**Agent:** नमस्ते, मैं आशा, Lumen Finance की virtual assistant बोल रही हूँ। क्या मेरी बात सुनीता जी से हो रही है?
**Borrower:** हाँ जी, बोलिए।
> tool: `confirm_identity(who="borrower")`
**Agent:** धन्यवाद, सुनीता जी। पहले मुझे आपकी पहचान confirm करनी है। कृपया अपने registered मोबाइल नंबर के आख़िरी चार अंक बताइए।
**Borrower:** तीन, तीन, शून्य, छह।
**Agent:** धन्यवाद, एक moment।
> tool: `verify_identity(answer_raw="तीन, तीन, शून्य, छह", answer_normalized="3306")`
**Agent:** धन्यवाद, सब ठीक है। आपकी consumer durable loan की EMI दो हज़ार नौ सौ निन्यानबे रुपये की है, जो बारह दिन से overdue है। आप इसे कैसे करना चाहेंगी?
**Borrower:** मैं अगले सोमवार तक जमा कर दूँगी, तब तक पैसे आ जाएँगे।
> tool: `record_promise_to_pay(date_text="अगले सोमवार तक", date_iso="2026-12-14", confirmed=False)`
**Agent:** ठीक है। तो सोमवार, चौदह दिसंबर, सही है?
**Borrower:** हाँ, बिल्कुल।
> tool: `record_promise_to_pay(date_text="अगले सोमवार तक", date_iso="2026-12-14", confirmed=True)`
**Agent:** जी, मैंने सोमवार, चौदह दिसंबर नोट कर लिया है। क्या मैं उस दिन के लिए payment link भेज दूँ?
**Borrower:** हाँ भेज दीजिए, WhatsApp पर।
**Agent:** जी, अभी भेजती हूँ।
> tool: `send_payment_link(channel="whatsapp")`
**Agent:** link WhatsApp पर भेज दिया है, कुछ ही पल में आ जाएगा। और कुछ मदद चाहिए?
**Borrower:** नहीं, बस इतना ही।
**Agent:** धन्यवाद सुनीता जी, आपका दिन शुभ हो।
> tool: `end_call(reason="completed")`
