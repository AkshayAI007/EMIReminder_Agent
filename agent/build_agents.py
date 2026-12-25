"""Generate the ElevenLabs configs for the Lumen Finance EMI reminder demo.

Usage: python agent/build_agents.py -> writes agent/configs/upcoming.json and overdue.json (no tools),
       agent/configs/tools/*.json, and agent/configs/*_tools.json once data/agents.json holds the tool IDs.
The *_tools.json files contain your own tool IDs, so Git ignores them.
The tool agents get each borrower from data/borrowers.json at call time. SCENARIOS only fills the no-tool agents.
"""

import json
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent
SAAVI = "LWFgMHXb8m0uANBUpzlq"  # Saavi - Firm, Polite and Professional

SCENARIOS = {
    "upcoming": {
        "name": "Lumen Finance - EMI Reminder (Upcoming)",
        "stability": 0.66,
        "vars": {
            "customer_name": "राहुल",
            "customer_name_en": "Rahul",
            "emi_status": "upcoming",
            "emi_amount_hi": "आठ हज़ार चार सौ पचास रुपये",
            "emi_amount_en": "eight thousand four hundred and fifty rupees",
            "due_date_hi": "सत्ताईस December",
            "due_date_en": "twenty-seventh December",
            "loan_type": "personal loan",
        },
    },
    "overdue": {
        "name": "Lumen Finance - EMI Reminder (Overdue)",
        "stability": 0.70,
        "vars": {
            "customer_name": "राहुल",
            "customer_name_en": "Rahul",
            "emi_status": "overdue",
            "emi_amount_hi": "आठ हज़ार चार सौ पचास रुपये",
            "emi_amount_en": "eight thousand four hundred and fifty rupees",
            "due_date_hi": "उन्नीस December",
            "due_date_en": "nineteenth December",
            "loan_type": "personal loan",
        },
    },
}

IGNORE_TERMS = [
    "haan",
    "haan ji",
    "ji",
    "ji haan",
    "achha",
    "accha",
    "hmm",
    "theek hai",
    "हाँ",
    "हां",
    "हाँ जी",
    "हां जी",
    "जी",
    "जी हाँ",
    "जी हां",
    "अच्छा",
    "हम्म",
    "हूँ",
    "ठीक है",
    "okay",
    "ok",
    "right",
    "mm-hmm",
]

KEYWORDS = [
    "Lumen Finance",
    "EMI",
    "UPI",
    "NACH",
    "auto-debit",
    "bounce",
    "penalty",
    "late fee",
    "salary",
    "due date",
    "PhonePe",
    "Google Pay",
    "Rahul",
    "Priya",
    "Amit",
    "Neha",
    "Suresh",
    "Kavita",
]


def client_tool(name: str, description: str, properties: dict, required: list, speech: str = "off") -> dict:
    """A tool that runs in the demo page (web/app.js), which forwards it to the backend."""
    return {
        "type": "client",
        "name": name,
        "description": description,
        "expects_response": True,
        "response_timeout_secs": 10,
        "pre_tool_speech": speech,  # off by default: speaking first risks claiming success before the result
        "tool_error_handling_mode": "passthrough",
        "parameters": {"type": "object", "properties": properties, "required": required},
    }


def text(description: str, enum: list | None = None) -> dict:
    return {"type": "string", "description": description} | ({"enum": enum} if enum else {})


TOOLS = [
    client_tool(
        "confirm_identity",
        "Check and record who answered, before mentioning any loan or EMI. A customer who only says yes is not "
        "confirmed: first ask for the last four digits of their registered mobile number or their date of birth, "
        "then call this with what they said. The other tools are refused until this returns ok for 'confirmed'.",
        {
            "result": text(
                "confirmed: says they are the customer and gave one of the two details. wrong_person: wrong "
                "number. unavailable: someone else answered or the customer cannot talk at all. "
                "not_verified: will not give, or does not know, either detail.",
                ["confirmed", "wrong_person", "unavailable", "not_verified"],
            ),
            "mobile_last4": text(
                "The four digits exactly as the customer said them, such as 5678. Never guess or fill in digits."
            ),
            "date_of_birth": text("The full date of birth the customer said, as YYYY-MM-DD. Never guess."),
            "better_time": text("When the customer can be reached, in a few English words, if given."),
        },
        ["result"],
    ),
    client_tool(
        "send_payment_link",
        "Send the payment link by SMS to the customer's registered number. Call when the customer asks for "
        "the link or agrees to receive it. The number and amount are already known; never ask for them. "
        "Before it, say only that you are sending it now, never that it was sent.",
        {},
        [],
        speech="force",  # this one can take seconds, so the customer hears a short line instead of silence
    ),
    client_tool(
        "save_outcome",
        "Save the result of the call. Call once the outcome is clear and before confirming it aloud. "
        "Call again if the customer changes their mind.",
        {
            "outcome": text(
                "promise_to_pay: gave an exact payment date. already_paid: says it is paid. dispute: disagrees "
                "with the EMI or amount, or says the loan is not theirs. cannot_pay: cannot give any date. refused: will "
                "not pay. callback_later: wants to talk at another time. do_not_call: asks you to stop calling.",
                [
                    "promise_to_pay",
                    "already_paid",
                    "dispute",
                    "cannot_pay",
                    "refused",
                    "callback_later",
                    "do_not_call",
                ],
            ),
            "payment_date": text("Required for promise_to_pay. Exact date as YYYY-MM-DD, never a guess."),
            "preferred_time": text("For callback_later: the day or time they asked for, in English."),
            "paid_on": text("For already_paid: the date they paid, as YYYY-MM-DD."),
            "paid_via": text("For already_paid: how they paid, such as UPI."),
            "reason": text(
                "The reason the customer gave, in a few neutral English words. No medical details."
            ),
        },
        ["outcome"],
    ),
    client_tool(
        "request_callback",
        "Ask a Lumen Finance team member to call the customer. Call before telling the customer about it.",
        {
            "topic": text("What the callback is about, in a few English words."),
            "preferred_time": text("The time the customer asked for, if they gave one."),
        },
        ["topic"],
    ),
]


def fill(value, variables: dict):
    """Bake sample customer details in. The CLI (1.21.0) rejects dynamic_variables."""
    if isinstance(value, str):
        for key, text in variables.items():
            value = value.replace("{{" + key + "}}", text)
        return value
    if isinstance(value, dict):
        return {k: fill(v, variables) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, variables) for v in value]
    return value


def build(scenario: dict, tool_ids: list | None = None) -> dict:
    config = {
        "agent": {
            "language": "hi",
            "hinglish_mode": True,
            "first_message": "नमस्ते, मैं Lumen Finance से सावी बोल रही हूँ। क्या मेरी बात {{customer_name}} जी से हो रही है?",
            "disable_first_message_interruptions": not tool_ids,
            "max_conversation_duration_message": "माफ़ कीजिए, अभी मुझे कॉल यहीं रोकनी होगी। आपके समय के लिए धन्यवाद।",
            "prompt": {
                "prompt": (HERE / "prompts" / ("tools.md" if tool_ids else "no_tools.md")).read_text(
                    encoding="utf-8"
                ),
                "llm": "gemini-3.5-flash",
                "temperature": 0.5,
                "reasoning_effort": "minimal",
                "max_tokens": -1,
                "timezone": "Asia/Kolkata",
                "cascade_timeout_seconds": 2.5,
                "backup_llm_config": {"preference": "override", "order": ["gpt-5.4-mini"]},
                "built_in_tools": {
                    "end_call": {
                        "type": "system",
                        "name": "end_call",
                        "description": (
                            "End the call only after your goodbye, and only once the customer has responded to "
                            "the confirmed outcome or has said goodbye themselves. Never call it in the turn "
                            "where you confirm a date or answer a question. Exceptions: wrong number, someone "
                            "other than the customer, a customer in a hurry, or repeated silence."
                        ),
                        "params": {"system_tool_type": "end_call"},
                    },
                    "language_detection": {
                        "type": "system",
                        "name": "language_detection",
                        "description": (
                            "MUST be called before your reply whenever the language you are about to speak differs "
                            "from the current call language. Call with 'en' as soon as the customer speaks a "
                            "full English sentence or asks for English, at any point in the call, even after "
                            "goodbyes. Call with 'hi' only when the customer's reply is mostly Hindi or they "
                            "ask for Hindi; never because Hinglish is the usual style, and never for a "
                            "short reply such as 'Yes, hello'. Hinglish is Hindi: English "
                            "words such as EMI, payment, okay, wait, salary or due date inside Hindi speech "
                            "are NOT a switch."
                        ),
                        "params": {
                            "system_tool_type": "language_detection",
                            "only_at_conversation_start": False,
                        },
                    },
                },
            },
        },
        "asr": {
            "quality": "high",
            "provider": "scribe_v3_live",
            "user_input_audio_format": "pcm_16000",
            "keywords": KEYWORDS,
        },
        "tts": {
            "voice_id": SAAVI,
            "model_id": "eleven_v4_turbo",
            "expressive_mode": False,
            "stability": scenario["stability"],
            "similarity_boost": 0.80,
            # The LLM writes numbers as words. The "elevenlabs" normaliser follows the call language,
            # so it read numbers in Hindi whenever she spoke English without a language switch.
            "text_normalisation_type": "system_prompt",
        },
        "turn": {
            "turn_model": "turn_v3",
            "turn_eagerness": "normal",
            "spelling_patience": "auto",
            "speculative_turn": True,
            "turn_timeout": 7.5,
            # Measured from when the customer last spoke, so it includes Saavi's own speech.
            "silence_end_call_timeout": 35,
            "interruption_ignore_terms": IGNORE_TERMS,
            "transcribe_on_disabled_interruptions": True,
            "soft_timeout_config": {
                "timeout_seconds": 2.5,
                "message": "अच्छा, देखती हूँ।",
                "use_llm_generated_message": False,
                "max_soft_timeouts_per_generation": 1,
                "disable_until_first_user_message": True,
            },
        },
        "conversation": {"max_duration_seconds": 240},
        "language_presets": {
            "en": {
                "overrides": {
                    "agent": {
                        "first_message": "Hello, this is Saavi calling from Lumen Finance. Am I speaking with {{customer_name_en}}?"
                    },
                    "turn": {"soft_timeout_config": {"message": "Okay, let me see."}},
                    # Saavi is verified with an Indian English accent on Flash v2.5, not on v4,
                    # which tends towards a native accent when a Hindi voice speaks English.
                    "tts": {
                        "model_id": "eleven_flash_v2_5",
                        "voice_id": SAAVI,
                        "stability": 0.62,
                        "similarity_boost": 0.80,
                        "speed": 0.97,
                    },
                }
            }
        },
    }
    if tool_ids:
        config["agent"]["prompt"]["tool_ids"] = tool_ids
    name = scenario["name"] + (" + Tools" if tool_ids else "")
    agent = {"name": name, "tags": ["demo", "emi-reminder"]}
    if not tool_ids:
        return agent | {"conversation_config": fill(config, scenario["vars"])}
    # The page supplies {{customer_name}} and the rest for each borrower, and their preferred language.
    allow = {"conversation_config_override": {"agent": {"language": True}}}
    return agent | {"conversation_config": config, "platform_settings": {"overrides": allow}}


def write(name: str, data: dict):
    path = HERE / "configs" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", path)


if __name__ == "__main__":
    ids_file = ROOT / "data" / "agents.json"
    ids = json.loads(ids_file.read_text(encoding="utf-8")).get("tools", {}) if ids_file.exists() else {}
    for tool in TOOLS:
        write(f"tools/{tool['name']}.json", {"tool_config": tool})
    for key, scenario in SCENARIOS.items():
        write(f"{key}.json", build(scenario))
        if ids:
            write(f"{key}_tools.json", build(scenario, [ids[tool["name"]] for tool in TOOLS]))
