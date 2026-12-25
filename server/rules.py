"""Call stages and tool rules. No Redis or web code here."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

DROPPED_AFTER = timedelta(minutes=5)  # calls are limited to four minutes
SEND_TIMEOUT = timedelta(seconds=30)  # the page gives up on a tool after ten
PROMISE_DAYS = 60
IDENTITY_ATTEMPTS = 2
NOT_VERIFIED = "NOT VERIFIED. Do not mention any loan, EMI, amount or date. Close the call politely."
NOT_SENT = "NOT SENT. Never tell the customer the link was sent, even if they insist."
OUTCOMES = (
    "promise_to_pay",
    "already_paid",
    "dispute",
    "cannot_pay",
    "refused",
    "callback_later",
    "do_not_call",
)
BEFORE_IDENTITY = ("callback_later", "do_not_call")  # reveal nothing, so anyone may ask for these
ESCALATE = ("dispute", "cannot_pay", "do_not_call")
DETAILS = ("payment_date", "paid_on", "paid_via", "reason")


@dataclass
class Result:
    reply: dict  # what the agent hears back
    changes: dict = field(default_factory=dict)  # fields to write on the call
    send_link: bool = False


def invalid(message: str) -> Result:
    return Result({"status": "invalid", "message": message})


def text(args: dict, key: str) -> str:
    return str(args.get(key) or "").strip()[:200]


def read_date(args: dict, key: str) -> date | None:
    try:
        return date.fromisoformat(args.get(key))
    except (TypeError, ValueError):
        return None


def confirm_identity(call: dict, args: dict, loan: dict | None) -> Result:
    result = args.get("result")
    if result not in ("confirmed", "wrong_person", "unavailable", "not_verified"):
        return invalid("result must be confirmed, wrong_person, unavailable or not_verified.")
    if result != "confirmed":
        return Result(
            {"status": "ok"},
            {"identity": result, "stage": "started", "better_time": text(args, "better_time")},
        )
    if call.get("identity") == "confirmed":
        return Result({"status": "ok"})
    return check_details(call, args, loan or {})


def check_details(call: dict, args: dict, loan: dict) -> Result:
    """A "yes" is not enough: one registered detail must match. The agent never learns the right answer,
    and the details themselves are never put in the reply or the saved changes."""
    attempts = int(call.get("identity_attempts") or 0)
    if attempts >= IDENTITY_ATTEMPTS:
        return Result({"status": "not_verified", "message": NOT_VERIFIED})
    digits = "".join(str(int(c)) for c in text(args, "mobile_last4") if c.isdecimal())
    born = read_date(args, "date_of_birth")
    if len(digits) != 4 and born is None:
        return invalid(
            "Ask for the last four digits of the registered mobile number, or the full date of birth. "
            "Send four digits, or the date as YYYY-MM-DD."
        )
    if len(digits) == 4 and loan.get("phone", "").endswith(digits):
        verified_by = "mobile number"
    elif born and born.isoformat() == loan.get("date_of_birth"):
        verified_by = "date of birth"
    else:
        attempts += 1
        if attempts >= IDENTITY_ATTEMPTS:
            return Result(
                {"status": "not_verified", "message": NOT_VERIFIED},
                {"identity": "not_verified", "identity_attempts": attempts},
            )
        return Result(
            {"status": "not_matched", "message": "Say it did not match and ask once more for either detail."},
            {"identity_attempts": attempts},
        )
    return Result(
        {"status": "ok"}, {"identity": "confirmed", "stage": "identity_confirmed", "verified_by": verified_by}
    )


def send_payment_link(call: dict, args: dict, today: date) -> Result:
    status = call.get("link_status")
    if status in ("sent", "paid"):
        return Result({"status": "already_sent"})
    if status == "sending":
        return Result({"status": "failed", "message": NOT_SENT})
    return Result({"status": "sending"}, {"link_status": "sending"}, send_link=True)


def save_outcome(call: dict, args: dict, today: date) -> Result:
    outcome = args.get("outcome")
    if outcome not in OUTCOMES:
        return invalid(f"outcome must be one of: {', '.join(OUTCOMES)}.")
    details = dict.fromkeys(DETAILS, "")
    details["reason"] = text(args, "reason")
    if outcome == "promise_to_pay":
        day = read_date(args, "payment_date")
        if day is None:
            return invalid(f"Ask for the exact payment day. Send it as YYYY-MM-DD; today is {today}.")
        if not today <= day <= today + timedelta(days=PROMISE_DAYS):
            return invalid(
                f"{day} is not accepted. Today is {today}. The date must be within the next {PROMISE_DAYS} days."
            )
        details["payment_date"] = day.isoformat()
    if outcome == "already_paid":
        if args.get("paid_on"):
            day = read_date(args, "paid_on")
            if day is None or day > today:
                return invalid(f"paid_on must be YYYY-MM-DD and not after today, {today}.")
            details["paid_on"] = day.isoformat()
        details["paid_via"] = text(args, "paid_via")
    if text(args, "preferred_time"):
        details["callback_time"] = text(args, "preferred_time")
    elif not call.get("callback"):  # a pending team callback keeps its time
        details["callback_time"] = ""
    return Result({"status": "ok"}, {"outcome": outcome, "stage": "outcome_saved", **details})


def request_callback(call: dict, args: dict, today: date) -> Result:
    topic = text(args, "topic").replace(";", ",")
    if not topic:
        return invalid("topic is needed.")
    topics = [t for t in call.get("callback", "").split("; ") if t]
    if topic not in topics:
        topics.append(topic)
    changes = {"callback": "; ".join(topics)}
    if text(args, "preferred_time"):
        changes["callback_time"] = text(args, "preferred_time")
    return Result({"status": "ok"}, changes)


TOOLS = {f.__name__: f for f in (confirm_identity, send_payment_link, save_outcome, request_callback)}


def apply(call: dict, tool: str, args: dict, today: date, loan: dict | None) -> Result:
    handler = TOOLS[tool]
    if call.get("stage") == "ended":
        return Result({"status": "refused", "message": "The call has ended."})
    if tool == "confirm_identity":
        return confirm_identity(call, args, loan)
    early = tool == "save_outcome" and args.get("outcome") in BEFORE_IDENTITY
    if call.get("identity") != "confirmed" and not early:
        return Result({"status": "refused", "message": "Confirm the customer's identity first."})
    return handler(call, args, today)


def end_changes(call: dict, reason: str) -> dict:
    changes = {"stage": "ended", "end_reason": reason}
    explained = (
        call.get("outcome")
        or call.get("callback")
        or call.get("link_status") in ("sent", "paid")
        or call.get("identity") in ("wrong_person", "unavailable", "not_verified")
    )
    if not explained:
        changes["outcome"] = "no_outcome"
    return changes


def outcome_record(call: dict) -> dict:
    """The structured result of one call."""
    outcome = call.get("outcome", "")
    link_sent = call.get("link_status") in ("sent", "paid")
    if outcome in ("", "no_outcome"):
        by_identity = {
            "wrong_person": "wrong_number",
            "unavailable": "callback_later" if call.get("better_time") else "not_available",
            "not_verified": "not_verified",
        }
        if call.get("identity") in by_identity:
            outcome = by_identity[call["identity"]]
        elif link_sent:
            outcome = "payment_link_sent"
        elif call.get("callback"):
            outcome = "callback_requested"
        else:
            outcome = "no_outcome"
    notes = [
        ("Reason", call.get("reason")),
        ("Team callback about", call.get("callback")),
        ("Call back", call.get("callback_time") or call.get("better_time")),
        ("Paid on", call.get("paid_on")),
        ("Paid by", call.get("paid_via")),
        ("Demo payment", "completed" if call.get("link_status") == "paid" else ""),
        ("Payment link", "failed to send" if call.get("link_status") == "failed" else ""),
    ]
    return {
        "borrower_id": call.get("borrower_id", ""),
        "verified": call.get("identity") == "confirmed",
        "outcome": outcome,
        "promise_to_pay_date": call.get("payment_date") or None,
        "payment_link_sent": link_sent,
        "escalate_to_human": outcome in ESCALATE or bool(call.get("callback")),
        "notes": "; ".join(f"{label}: {value}" for label, value in notes if value),
    }


def send_stalled(call: dict, now: datetime) -> bool:
    """True when a send was started but its result was never recorded, so it may be tried again."""
    started = call.get("link_started_at")
    return (
        call.get("link_status") == "sending"
        and bool(started)
        and now - datetime.fromisoformat(started) > SEND_TIMEOUT
    )


def view_stage(call: dict, now: datetime) -> str:
    if call["stage"] != "ended" and now - datetime.fromisoformat(call["started_at"]) > DROPPED_AFTER:
        return "dropped"
    return call["stage"]
