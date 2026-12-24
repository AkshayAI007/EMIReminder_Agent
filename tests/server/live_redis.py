"""One full call against the real Redis in .env. Run: uv run python -m tests.server.live_redis
Removes only the keys it creates."""

import os
import time
import uuid

import redis
from dotenv import load_dotenv

from server.sms import send_demo_sms
from server.store import Store

load_dotenv()
r = redis.from_url(os.environ["REDIS_URL"].strip(), decode_responses=True, socket_timeout=5)
loan_id, conv = f"TEST-{uuid.uuid4().hex[:8]}", f"test_{uuid.uuid4().hex}"
loan = {
    "loan_id": loan_id,
    "customer": "Test",
    "phone": "+910000004242",
    "date_of_birth": "1990-08-15",
    "amount": 8450,
}
s = Store(r, send_demo_sms, "http://127.0.0.1:8000", {"upcoming": loan})
token = None


def timed(label, fn):
    t = time.perf_counter()
    out = fn()
    print(f"{label:32}{(time.perf_counter() - t) * 1000:6.0f} ms  {out if isinstance(out, dict) else ''}")
    return out


try:
    r.ping()
    timed("start", lambda: s.start_call(conv, "upcoming"))
    assert timed("link too early", lambda: s.run_tool(conv, "send_payment_link", {}))["status"] == "refused"
    wrong = {"result": "confirmed", "mobile_last4": "1111"}
    right = {"result": "confirmed", "date_of_birth": "1990-08-15"}
    assert (
        timed("wrong digits", lambda: s.run_tool(conv, "confirm_identity", wrong))["status"] == "not_matched"
    )
    assert timed("identity", lambda: s.run_tool(conv, "confirm_identity", right))["status"] == "ok"
    assert timed("link", lambda: s.run_tool(conv, "send_payment_link", {}))["status"] == "sent"
    assert timed("link again", lambda: s.run_tool(conv, "send_payment_link", {}))["status"] == "already_sent"
    timed("callback", lambda: s.run_tool(conv, "request_callback", {"topic": "late fee"}))
    timed("end", lambda: s.end_call(conv, "customer"))
    call = s.get_call(conv)
    token = call["link_token"]
    timed("pay", lambda: s.pay_link(token)["status"])
    call = s.get_call(conv)
    assert (call["stage"], call["link_status"], call["callback"]) == ("ended", "paid", "late fee")
    print([f"{e['type']}:{e['status']}" for e in s.events(conv)])
    assert 0 < r.ttl(f"call:{conv}") <= 7 * 86400
    print("PASS")
finally:
    keys = [f"call:{conv}", f"call:{conv}:events", f"loan:{loan_id}:calls"]
    r.delete(*keys, *([f"link:{token}"] if token else []))
    print("keys left", r.dbsize())
