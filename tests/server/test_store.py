from datetime import timedelta

import fakeredis
import pytest
import redis

from server.store import DAY, NotFound, Store, now

LOAN = {
    "loan_id": "L1",
    "customer": "Rahul",
    "phone": "+910000004242",
    "date_of_birth": "1990-08-15",
    "amount": 8450,
}
LOANS = {"upcoming": LOAN}


class Sms:
    def __init__(self, ok=True):
        self.ok, self.sent = ok, []

    def __call__(self, phone, text):
        self.sent.append((phone, text))
        return self.ok


@pytest.fixture
def r():
    return fakeredis.FakeRedis(decode_responses=True)


def ready(r, sms=None):
    s = Store(r, sms or Sms(), "http://127.0.0.1:8000", LOANS)
    s.start_call("c1", "upcoming")
    s.run_tool("c1", "confirm_identity", {"result": "confirmed", "mobile_last4": "4242"})
    return s


def test_start_is_idempotent_and_sets_expiry(r):
    s = ready(r)
    s.start_call("c1", "upcoming")
    assert s.get_call("c1")["stage"] == "identity_confirmed"
    assert r.lrange("loan:L1:calls", 0, -1) == ["c1"]
    assert 0 < r.ttl("call:c1") <= 7 * DAY and 0 < r.ttl("call:c1:events") <= 7 * DAY
    assert 0 < r.ttl("loan:L1:calls") <= 90 * DAY


def test_failed_check_is_stored_without_the_details(r):
    s = Store(r, Sms(), "http://127.0.0.1:8000", LOANS)
    s.start_call("c2", "upcoming")
    replies = [
        s.run_tool("c2", "confirm_identity", {"result": "confirmed", "mobile_last4": n})["status"]
        for n in ("9999", "8888", "4242")
    ]
    assert replies == ["not_matched", "not_verified", "not_verified"]
    assert s.run_tool("c2", "send_payment_link", {})["status"] == "refused"
    saved = str((s.get_call("c2"), s.events("c2")))
    assert "'9999'" not in saved and "'8888'" not in saved and "'4242'" not in saved


def test_link_sent_once_and_hides_number(r):
    sms = Sms()
    s = ready(r, sms)
    first = s.run_tool("c1", "send_payment_link", {})
    again = s.run_tool("c1", "send_payment_link", {})
    assert first == {"status": "sent", "number_ends_with": "42"}
    assert again == {"status": "already_sent", "number_ends_with": "42"}
    assert len(sms.sent) == 1 and "8,450" in sms.sent[0][1]
    everything = str([r.hgetall(k) for k in r.keys("call:c1")] + s.events("c1"))
    assert LOAN["phone"] not in everything


def test_failed_sms_is_not_reported_as_sent_and_can_retry(r):
    sms = Sms(ok=False)
    s = ready(r, sms)
    assert s.run_tool("c1", "send_payment_link", {})["status"] == "failed"
    assert s.get_call("c1")["link_status"] == "failed"
    assert not s.get_call("c1").get("sms_text")
    sms.ok = True
    assert s.run_tool("c1", "send_payment_link", {})["status"] == "sent"


def test_sms_crash_is_a_failure(r):
    def boom(phone, text):
        raise RuntimeError("secret detail")

    s = ready(r, boom)
    assert s.run_tool("c1", "send_payment_link", {})["status"] == "failed"
    assert s.get_call("c1")["link_status"] == "failed"


def test_refused_step_is_recorded(r):
    s = Store(r, Sms(), "http://x", LOANS)
    s.start_call("c1", "upcoming")
    assert s.run_tool("c1", "send_payment_link", {})["status"] == "refused"
    assert s.events("c1")[-1]["type"] == "send_payment_link"
    assert s.events("c1")[-1]["status"] == "refused"


def test_payment_after_call_ended(r):
    s = ready(r)
    s.run_tool("c1", "send_payment_link", {})
    s.end_call("c1", "customer")
    token = s.get_call("c1")["link_token"]
    assert s.get_link(token)["status"] == "created"
    s.pay_link(token)
    s.pay_link(token)
    assert s.get_link(token)["status"] == "paid"
    call = s.get_call("c1")
    assert call["link_status"] == "paid" and call["stage"] == "ended"
    assert [e["type"] for e in s.events("c1")].count("demo_payment") == 1


def test_end_is_idempotent(r):
    s = ready(r)
    s.end_call("c1", "agent")
    s.end_call("c1", "tab_closed")
    assert s.get_call("c1")["end_reason"] == "agent"
    assert s.get_call("c1")["outcome"] == "no_outcome"
    assert [e["type"] for e in s.events("c1")].count("ended") == 1


def test_unknown_ids(r):
    s = Store(r, Sms(), "http://x", LOANS)
    for fn in (
        lambda: s.get_call("x"),
        lambda: s.run_tool("x", "confirm_identity", {}),
        lambda: s.end_call("x", "a"),
        lambda: s.get_link("x"),
        lambda: s.pay_link("x"),
    ):
        with pytest.raises(NotFound):
            fn()
    assert r.dbsize() == 0


def test_record_logged_once(r):
    logged = []
    s = Store(r, Sms(), "http://x", LOANS, logged.append)
    s.start_call("c1", "upcoming")
    s.run_tool("c1", "save_outcome", {"outcome": "do_not_call"})
    s.end_call("c1", "agent")
    s.end_call("c1", "tab_closed")
    assert len(logged) == 1
    assert (
        logged[0]["outcome"] == "do_not_call" and logged[0]["escalate_to_human"] and not logged[0]["verified"]
    )


def break_link_write(r, monkeypatch, failures):
    """Make the write that records the send result fail this many times."""
    real, left = r.pipeline, [failures]

    def pipeline(*args, **kwargs):
        if not args and not kwargs and left[0]:  # redis.transaction() always passes arguments
            left[0] -= 1
            raise redis.ConnectionError("blip")
        return real(*args, **kwargs)

    monkeypatch.setattr(r, "pipeline", pipeline)


def test_redis_blip_after_sms_still_records_it_as_sent(r, monkeypatch):
    sms = Sms()
    s = ready(r, sms)
    break_link_write(r, monkeypatch, 1)
    assert s.run_tool("c1", "send_payment_link", {})["status"] == "sent"
    assert s.get_call("c1")["link_status"] == "sent" and len(sms.sent) == 1


def test_unrecorded_send_is_truthful_and_can_be_retried_later(r, monkeypatch):
    sms = Sms()
    s = ready(r, sms)
    break_link_write(r, monkeypatch, 3)
    assert s.run_tool("c1", "send_payment_link", {})["status"] == "sent"
    assert s.get_call("c1")["link_status"] == "sending"
    assert s.run_tool("c1", "send_payment_link", {})["status"] == "failed"  # may still be in progress
    r.hset("call:c1", "link_started_at", (now() - timedelta(minutes=1)).isoformat())
    assert s.run_tool("c1", "send_payment_link", {})["status"] == "sent"
    assert s.get_call("c1")["link_status"] == "sent" and len(sms.sent) == 2
