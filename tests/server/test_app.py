from datetime import date

import fakeredis
import pytest
import redis
from fastapi.testclient import TestClient

from server import borrowers
from server.app import create_app
from server.sms import send_demo_sms
from server.store import Store


@pytest.fixture
def client():
    store = Store(
        fakeredis.FakeRedis(decode_responses=True),
        send_demo_sms,
        "http://127.0.0.1:8000",
        borrowers.load(),
    )
    return TestClient(create_app(store), base_url="http://127.0.0.1:8000")


def tool(client, name, **args):
    return client.post(f"/api/calls/conv_1/tools/{name}", json=args)


def test_full_call(client):
    assert (
        client.post("/api/calls", json={"conversation_id": "conv_1", "borrower_id": "B001"}).status_code
        == 200
    )
    assert tool(client, "send_payment_link").json()["status"] == "refused"
    assert tool(client, "confirm_identity", result="confirmed").json()["status"] == "invalid"
    assert tool(client, "confirm_identity", result="confirmed", mobile_last4="4242").json()["status"] == "ok"
    assert tool(client, "send_payment_link").json()["status"] == "sent"
    state = client.get("/api/calls/conv_1").json()
    assert "/pay/" in state["call"]["sms_text"]
    token = state["call"]["link_token"]
    assert client.get(f"/pay/{token}").status_code == 200
    assert client.get(f"/api/links/{token}").json()["amount"] == "8450"
    assert client.post("/api/calls/conv_1/end", json={"reason": "agent"}).status_code == 200
    assert client.post(f"/api/links/{token}/pay").json()["status"] == "paid"
    state = client.get("/api/calls/conv_1").json()
    assert state["call"]["stage"] == "ended" and state["call"]["link_status"] == "paid"
    text = client.get("/api/calls/conv_1").text
    assert "+91" not in text and '"4242"' not in text and "1990-08-15" not in text


def test_bad_requests(client):
    assert (
        client.post("/api/calls", json={"conversation_id": "conv_1", "borrower_id": "x"}).status_code == 404
    )
    assert (
        client.post("/api/calls", json={"conversation_id": "a b*", "borrower_id": "B001"}).status_code == 422
    )
    assert client.get("/api/calls/nope").status_code == 404
    assert tool(client, "drop_table").status_code == 404
    assert client.get("/api/links/nope").status_code == 404


def test_foreign_host_and_origin_refused(client):
    body = {"conversation_id": "conv_1", "borrower_id": "B001"}
    assert client.post("/api/calls", json=body, headers={"host": "evil.example"}).status_code == 400
    assert client.post("/api/calls", json=body, headers={"origin": "https://evil.example"}).status_code == 403


def test_redis_down_is_clean_error():
    class Down:
        def __getattr__(self, name):
            def fail(*a, **k):
                raise redis.ConnectionError("rediss://default:secret@host")

            return fail

    c = TestClient(create_app(Store(Down(), send_demo_sms, "http://x", {})), base_url="http://127.0.0.1:8000")
    r = c.get("/api/config")
    assert r.status_code == 503 and "secret" not in r.text


def test_borrowers_and_relative_dates(client):
    people = client.get("/api/config").json()["borrowers"]
    assert 5 <= len(people) <= 10 and {p["status"] for p in people} == {"upcoming", "overdue"}
    for p in people:
        assert (p["days_overdue"] > 0) is (p["status"] == "overdue") and all(p["variables"].values())
    d = borrowers.details(borrowers.load()["B003"], date(2027, 1, 3))
    assert (d["due_date"], d["days_overdue"]) == ("2026-12-29", 5)
    assert (
        d["variables"]["due_date_hi"] == "उनतीस December"
        and d["variables"]["due_date_en"] == "twenty-ninth December"
    )
    assert len(borrowers.HINDI) == len(borrowers.ENGLISH) == 31
