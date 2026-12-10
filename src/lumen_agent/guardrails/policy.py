"""Conversation-policy limits and the stop-request check (plan section 3, global interrupts).

The prompt tells the model to respect a request to stop. This module makes sure it happens even
if the model doesn't: the stop phrases are matched in code on every user turn, and the call ends
with a fixed goodbye.
"""

from __future__ import annotations

import re

from ..models import Language

# How many times the agent steers back before offering to call another time, and how many warnings
# abuse gets. After the limit the tool result tells the model to end the call, and code does too.
MAX_OFF_TOPIC_REDIRECTS = 2
MAX_ABUSE_WARNINGS = 1

# Clear requests never to be called again. Kept narrow on purpose: "don't call me now" is a
# callback request, not a stop request, so each pattern needs "again", "never" or "stop".
_STOP = [
    r"\bstop (calling|phoning|ringing|bothering|these calls|the calls|those calls)\b",
    r"\b(don'?t|do not|never) (ever )?(call|phone|ring|contact) (me|us)"
    r"( again| anymore| any more)\b",
    r"\bdo not call\b",
    r"\bnever (call|phone|contact) (me|us)\b",
    r"\bno more calls\b",
    r"\b(never|don'?t|do not) want (you|anyone|them) to (call|phone|ring|contact)\b",
    r"\bremove (my|this) (number|name|phone)\b",
    r"\b(dobara|dubara|phir se|dobaara|kabhi)\b.{0,20}\b(call|phone|fone) (mat|na)\b",
    r"\b(call|phone|fone) (karna|karne|karo)? ?(band|mat)\b.{0,15}\b(dobara|dubara|kabhi|ab)\b",
    r"(दोबारा|दुबारा|फिर से|कभी)\s*(कॉल|फ़ोन|फोन|call)\s*मत",
    r"(कॉल|फ़ोन|फोन)\s*करना\s*बंद",
    r"(कॉल|फ़ोन|फोन)\s*बंद\s*(करो|कीजिए|करिए)",
]
_STOP_RE = [re.compile(p, re.IGNORECASE) for p in _STOP]

STOP_GOODBYE = {
    Language.EN: "Understood, I won't call again. I'm sorry for the trouble. Goodbye.",
    Language.HI: "ठीक है, मैं दोबारा कॉल नहीं करूँगी। परेशानी के लिए माफ़ कीजिए। नमस्कार।",
}
ABUSE_GOODBYE = {
    Language.EN: "I'll end the call here. Take care, goodbye.",
    Language.HI: "मैं यहीं call समाप्त करती हूँ। ध्यान रखिए, नमस्कार।",
}


def detect_stop_request(text: str) -> bool:
    """True if the borrower clearly asked not to be called again."""
    return any(p.search(text) for p in _STOP_RE)
