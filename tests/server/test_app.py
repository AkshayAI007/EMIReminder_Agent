from datetime import date
from pathlib import Path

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


def test_preview_config_does_not_need_redis_or_expose_agent_ids():
    class Down:
        def ping(self):
            raise redis.ConnectionError("offline")

    app = create_app(Store(Down(), send_demo_sms, "http://127.0.0.1:8000", borrowers.load()))
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        assert c.get("/api/config").status_code == 503
        response = c.get("/api/preview-config")
        assert response.status_code == 200
        data = response.json()
        assert len(data["borrowers"]) == 6
        assert "agents" not in data
        assert "phone" not in data["borrowers"][0]


def start(client, conv_id, borrower_id):
    body = {"conversation_id": conv_id, "borrower_id": borrower_id}
    assert client.post("/api/calls", json=body).status_code == 200


def send(client, conv_id, name, **args):
    return client.post(f"/api/calls/{conv_id}/tools/{name}", json=args).json()


def test_log_is_empty_before_any_call(client):
    assert client.get("/api/log").json() == {"calls": []}


def test_log_lists_calls_newest_first_with_their_results(client):
    start(client, "conv_a", "B001")
    send(client, "conv_a", "confirm_identity", result="confirmed", mobile_last4="4242")
    send(client, "conv_a", "send_payment_link")
    client.post("/api/calls/conv_a/end", json={"reason": "agent"})
    start(client, "conv_b", "B004")

    response = client.get("/api/log")
    newest, oldest = response.json()["calls"]
    assert (newest["conversation_id"], newest["stage"], newest["ended_at"]) == ("conv_b", "started", None)
    assert (oldest["name"], oldest["amount"], oldest["loan_type"]) == ("Rahul Mehta", 8450, "personal loan")
    assert oldest["verified"] is True and oldest["outcome"] == "payment_link_sent"
    assert oldest["link_status"] == "sent" and oldest["seconds"] >= 0
    assert "+91" not in response.text and "1990-08-15" not in response.text and "4242" not in response.text


def test_follow_up_can_be_marked_handled_once(client):
    start(client, "conv_a", "B004")
    send(client, "conv_a", "confirm_identity", result="confirmed", mobile_last4="7890")
    send(client, "conv_a", "save_outcome", outcome="cannot_pay", reason="job loss")

    first = client.post("/api/calls/conv_a/handled")
    assert first.status_code == 200 and first.json()["handled_at"]
    assert client.post("/api/calls/conv_a/handled").json() == first.json()
    row = client.get("/api/log").json()["calls"][0]
    assert (row["escalate_to_human"], row["reason"], row["handled_at"]) == (
        True,
        "job loss",
        first.json()["handled_at"],
    )
    events = client.get("/api/calls/conv_a").json()["events"]
    assert [e["type"] for e in events].count("handled") == 1


def test_only_calls_needing_a_person_can_be_handled(client):
    start(client, "conv_a", "B001")
    assert client.post("/api/calls/conv_a/handled").status_code == 409
    assert client.post("/api/calls/nope/handled").status_code == 404


def test_browser_must_revalidate_page_files(client):
    for path in ["/", "/style.css", "/app.js", "/js/call.js", "/pay.js", "/api/preview-config"]:
        assert client.get(path).headers["cache-control"] == "no-cache", path


def test_pages_ask_for_versioned_files_so_stale_copies_are_skipped(client):
    assert 'href="/style.css?v=3"' in client.get("/").text and 'src="/app.js?v=3"' in client.get("/").text
    page = (Path(__file__).parents[2] / "web" / "pay.html").read_text(encoding="utf-8")
    assert 'href="/style.css?v=3"' in page and 'src="/pay.js?v=2"' in page
