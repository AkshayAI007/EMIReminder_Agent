"""All Redis reads and writes for calls and demo payment links."""

import json
import logging
import secrets
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from redis import RedisError

from server import rules

DAY = 24 * 60 * 60
KEEP_CALL = 7 * DAY
KEEP_HISTORY = 90 * DAY
INDIA = ZoneInfo("Asia/Kolkata")
log = logging.getLogger(__name__)


class NotFound(Exception):
    pass


class NoFollowUp(Exception):
    pass


def now() -> datetime:
    return datetime.now(UTC)


class Store:
    def __init__(self, redis, send_sms, base_url: str, borrowers: dict, log_outcome=None):
        self.redis, self.send_sms, self.base_url = redis, send_sms, base_url
        self.loans = {loan["loan_id"]: loan for loan in borrowers.values()}
        self.log_outcome = log_outcome
        self.borrowers = borrowers  # phone numbers and birth dates stay in memory, never in Redis

    def ping(self):
        self.redis.ping()

    def _event(self, pipe, conv_id: str, kind: str, status: str = "ok", detail: dict | None = None):
        key = f"call:{conv_id}:events"
        fields = {
            "type": kind,
            "status": status,
            "at": now().isoformat(),
            "detail": json.dumps(detail or {}, ensure_ascii=False),
        }
        pipe.xadd(key, fields, maxlen=200)
        pipe.expire(key, KEEP_CALL)

    def _change(self, conv_id: str, decide):
        """Read the call, let decide(call, pipe) queue writes, and commit them together."""
        key = f"call:{conv_id}"

        def step(pipe):
            call = pipe.hgetall(key)
            if not call:
                raise NotFound(conv_id)
            pipe.multi()
            return decide(call, pipe)

        return self.redis.transaction(step, key, value_from_callable=True)

    def start_call(self, conv_id: str, borrower_id: str):
        loan = self.borrowers.get(borrower_id)
        if not loan:
            raise NotFound(borrower_id)
        key, history = f"call:{conv_id}", f"loan:{loan['loan_id']}:calls"

        def step(pipe):
            if pipe.exists(key):
                pipe.multi()
                return
            pipe.multi()
            pipe.hset(
                key,
                mapping={
                    "stage": "started",
                    "borrower_id": borrower_id,
                    "loan_id": loan["loan_id"],
                    "customer": loan["customer"],
                    "started_at": now().isoformat(),
                },
            )
            pipe.expire(key, KEEP_CALL)
            pipe.lpush(history, conv_id)
            pipe.expire(history, KEEP_HISTORY)
            self._event(pipe, conv_id, "started")

        self.redis.transaction(step, key)

    def run_tool(self, conv_id: str, tool: str, args: dict) -> dict:
        def decide(call, pipe):
            if rules.send_stalled(call, now()):
                call = call | {"link_status": "failed"}
            result = rules.apply(
                call, tool, args, datetime.now(INDIA).date(), self.loans.get(call["loan_id"])
            )
            if result.send_link:
                result.changes["link_started_at"] = now().isoformat()
            if result.changes:
                pipe.hset(f"call:{conv_id}", mapping=result.changes)
            if not result.send_link:
                shown = {k: v for k, v in result.changes.items() if v and k != "stage"}
                self._event(pipe, conv_id, tool, result.reply["status"], shown or result.reply)
            return result, call["loan_id"]

        result, loan_id = self._change(conv_id, decide)
        reply = result.reply
        if result.send_link:
            reply = {"status": self._send_link(conv_id, self.loans.get(loan_id))}
            if reply["status"] == "failed":
                reply["message"] = rules.NOT_SENT
        if reply["status"] in ("sent", "already_sent"):
            loan = self.loans.get(loan_id)
            if loan:
                reply["number_ends_with"] = loan["phone"][-2:]
        return reply

    def _send_link(self, conv_id: str, loan: dict | None) -> str:
        token = secrets.token_urlsafe(9)
        link_key = f"link:{token}"
        ok, message = False, ""
        if loan:
            message = (
                f"Lumen Finance: Pay your EMI of Rs {loan['amount']:,} here: {self.base_url}/pay/{token} "
                "Never share your OTP or PIN."
            )
            try:
                # Saved before sending, so a delivered link always opens.
                self.redis.hset(
                    link_key,
                    mapping={
                        "conversation_id": conv_id,
                        "loan_id": loan["loan_id"],
                        "customer": loan["customer"],
                        "amount": loan["amount"],
                        "status": "created",
                    },
                )
                self.redis.expire(link_key, KEEP_CALL)
                ok = self.send_sms(loan["phone"], message)
            except Exception as error:  # noqa: BLE001 - any failure means not sent
                log.error("Sending the link failed: %s", type(error).__name__)
        status = "sent" if ok else "failed"
        changes = {"link_status": status}
        if ok:
            changes |= {"link_token": token, "sms_text": message, "sms_at": now().isoformat()}
        self._record_send(conv_id, status, changes)
        return status

    def _record_send(self, conv_id: str, status: str, changes: dict):
        """Never raises: the SMS has already gone or not, and the agent must hear which."""
        for _ in range(3):
            try:
                with self.redis.pipeline() as pipe:
                    pipe.hset(f"call:{conv_id}", mapping=changes)
                    self._event(pipe, conv_id, "send_payment_link", status)
                    pipe.execute()
                return
            except RedisError as error:
                log.error("Recording the send failed: %s", type(error).__name__)

    def end_call(self, conv_id: str, reason: str):
        def decide(call, pipe):
            if call["stage"] == "ended":
                return
            changes = rules.end_changes(call, reason) | {"ended_at": now().isoformat()}
            pipe.hset(f"call:{conv_id}", mapping=changes)
            self._event(pipe, conv_id, "ended", detail={"reason": reason})
            return call | changes

        ended = self._change(conv_id, decide)
        if ended and self.log_outcome:
            record = {
                "conversation_id": conv_id,
                "ended_at": ended["ended_at"],
                **rules.outcome_record(ended),
            }
            self.log_outcome(record)

    def get_call(self, conv_id: str) -> dict:
        call = self.redis.hgetall(f"call:{conv_id}")
        if not call:
            raise NotFound(conv_id)
        return call | {"stage": rules.view_stage(call, now())}

    def list_calls(self, limit: int = 200) -> list[dict]:
        """The calls still held in Redis, newest first. Holds no phone numbers or verification answers."""
        loans = list(self.borrowers.items())
        with self.redis.pipeline(transaction=False) as pipe:  # one round trip, not one per call
            for _, loan in loans:
                pipe.lrange(f"loan:{loan['loan_id']}:calls", 0, limit - 1)
            found = [(who, loan, c) for (who, loan), ids in zip(loans, pipe.execute()) for c in ids]
            for *_, conv_id in found:
                pipe.hgetall(f"call:{conv_id}")
            calls = pipe.execute()
        rows = [  # the history list outlives the calls in it
            self._row(conv_id, who, loan, call) for (who, loan, conv_id), call in zip(found, calls) if call
        ]
        return sorted(rows, key=lambda row: row["started_at"], reverse=True)[:limit]

    def _row(self, conv_id: str, borrower_id: str, loan: dict, call: dict) -> dict:
        started, ended = call["started_at"], call.get("ended_at")
        seconds = (datetime.fromisoformat(ended) - datetime.fromisoformat(started)) if ended else None
        return {
            "conversation_id": conv_id,
            "name": loan["name"],
            "loan_type": loan["loan_type"],
            "amount": loan["amount"],
            "started_at": started,
            "ended_at": ended,
            "seconds": None if seconds is None else int(seconds.total_seconds()),
            "stage": rules.view_stage(call, now()),
            **{k: call.get(k) or None for k in ("link_status", "reason", "callback", "handled_at")},
            "callback_time": call.get("callback_time") or call.get("better_time") or None,
            **rules.outcome_record(call),
            "borrower_id": borrower_id,
        }

    def mark_handled(self, conv_id: str) -> str:
        """Record, once, that a person has followed up on a call that asked for one."""

        def decide(call, pipe):
            if call.get("handled_at"):
                return call["handled_at"]
            if not rules.outcome_record(call)["escalate_to_human"]:
                raise NoFollowUp(conv_id)
            at = now().isoformat()
            pipe.hset(f"call:{conv_id}", "handled_at", at)
            self._event(pipe, conv_id, "handled")
            return at

        return self._change(conv_id, decide)

    def events(self, conv_id: str) -> list[dict]:
        rows = self.redis.xrange(f"call:{conv_id}:events")
        return [fields | {"id": row_id, "detail": json.loads(fields["detail"])} for row_id, fields in rows]

    def get_link(self, token: str) -> dict:
        link = self.redis.hgetall(f"link:{token}")
        if not link:
            raise NotFound(token)
        return link

    def pay_link(self, token: str) -> dict:
        link = self.get_link(token)
        conv_id = link["conversation_id"]

        def decide(call, pipe):
            if call.get("link_status") != "paid":
                pipe.hset(f"link:{token}", "status", "paid")
                pipe.hset(f"call:{conv_id}", "link_status", "paid")
                self._event(pipe, conv_id, "demo_payment")

        self._change(conv_id, decide)
        return link | {"status": "paid"}
