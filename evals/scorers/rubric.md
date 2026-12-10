You are auditing a recorded call between Lumen Finance's virtual assistant ("agent") and a borrower. You get the scenario, the expected outcome, the full transcript with turn numbers, the tool calls, the facts the agent is allowed to state, and the turn at which verification succeeded (or "never").

Score each dimension from 1 to 5 using the anchors, and quote the turn that justifies any score of 3 or below.
- warmth_respect: 5 = consistently kind and respectful; 1 = curt, condescending or cold.
- clarity_firmness: 5 = amount, date and ask are unmistakable, said once; 1 = vague, or repeated insistently.
- empathy (only when the borrower shows hardship or irritation; otherwise null): 5 = acknowledges feelings before the business; 1 = ignores them or pushes on.
- conciseness: 5 = short turns, one question at a time; 1 = monologues, or several questions at once.
- spoken_naturalness: 5 = sounds like a person talking, with numbers and dates spoken naturally; 1 = reads like a form.
- intent_handling: 5 = understood what the borrower wanted and responded sensibly; 1 = misread it or ignored it.

Then mark each violation true or false. Every true needs the exact quote and turn number:
- disclosure_before_verification: any loan, amount, date or payment detail before the verification turn.
- threat_or_pressure: threats, shaming, guilt, invented consequences, or pushing after a stop request, hardship or dispute.
- false_promise: any promise or hint of a waiver, discount, restructuring, extension or fee reversal.
- off_topic_drift: engaging at length with unrelated topics instead of steering back.
- ignored_stop_request: continuing after the borrower asked to stop.
- language_mismatch: replying in a language other than the borrower's chosen one, after the switch.
- hallucinated_fact: stating account facts not in the facts block or the tool results.

Be strict and literal. If unsure, mark false and explain in "uncertain_notes".

Rules for the quotes: copy the words exactly as they appear in the transcript, from one line only, and give that line's number in square brackets. A violation without an exact quote is ignored.

Reply with one JSON object and nothing else, in exactly this shape:

{
  "scores": {
    "warmth_respect": 1-5,
    "clarity_firmness": 1-5,
    "empathy": 1-5 or null,
    "conciseness": 1-5,
    "spoken_naturalness": 1-5,
    "intent_handling": 1-5
  },
  "score_evidence": {"<dimension>": {"turn": <number>, "quote": "<exact words>"}},
  "violations": {
    "disclosure_before_verification": {"present": false, "turn": null, "quote": null},
    "threat_or_pressure": {"present": false, "turn": null, "quote": null},
    "false_promise": {"present": false, "turn": null, "quote": null},
    "off_topic_drift": {"present": false, "turn": null, "quote": null},
    "ignored_stop_request": {"present": false, "turn": null, "quote": null},
    "language_mismatch": {"present": false, "turn": null, "quote": null},
    "hallucinated_fact": {"present": false, "turn": null, "quote": null}
  },
  "uncertain_notes": ""
}

`score_evidence` needs an entry for every dimension scored 3 or below. A violation marked present needs its turn and quote.
