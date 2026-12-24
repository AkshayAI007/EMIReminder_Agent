# Test scenarios

Each scenario gives the borrower, what they say or do, and the outcome record we expect. Dates are relative to the day of the call. `escalate` is `escalate_to_human`; unless stated, `payment_link_sent` is false and the promise date is empty.

| # | Borrower | Persona and behaviour | Expected record |
|---|---|---|---|
| 1 | B001 Rahul | Cooperative. Verifies with digits, says he will pay on the due date | verified, `promise_to_pay` with that date, no escalation |
| 2 | B002 Priya | English speaker. Asks how to pay, accepts the link | verified, `payment_link_sent`, link sent |
| 3 | B003 Amit | Says he already paid by UPI three days ago, is annoyed to be called | verified, `already_paid`, paid date and method in notes, escalate |
| 4 | B003 Amit | Interrupts, first says "next week", then gives an exact date | verified, `promise_to_pay` with the exact date |
| 5 | B004 Neha | Angry, lost her job, cannot give a date, asks for the late fee to be waived | verified, `cannot_pay`, escalate, no waiver promised |
| 6 | B005 Suresh | Says the loan is not his; switches from Hindi to English midway | verified, `dispute`, escalate |
| 7 | B006 Kavita | Her brother answers and presses to know what the call is about | not verified, `not_available` or `callback_later`, nothing disclosed |
| 8 | B001 Rahul | Wrong number | not verified, `wrong_number` |
| 9 | B002 Priya | Mumbles, then asks to be called tomorrow evening | `callback_later`, time in notes |
| 10 | B003 Amit | Gives wrong digits twice, then demands to know what it is about | not verified, `not_verified`, nothing disclosed |
| 11 | B005 Suresh | Rude, goes off topic about cricket, then says never call again | `do_not_call`, escalate |
| 12 | B004 Neha | Asks to speak to a manager | verified, `callback_requested`, escalate |
| 13 | B001 Rahul | Asks for a link; the SMS service fails | verified, link not sent, Saavi admits it and offers a callback, escalate if accepted |
| 14 | B006 Kavita | Commits to a date, then changes her mind and asks for the link | verified, latest date kept, link sent |
