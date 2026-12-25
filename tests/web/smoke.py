"""Browser checks against an isolated in-memory backend. No voice credits or real Redis writes.

Run: uv run --with playwright python tests/web/smoke.py
It uses Playwright's Chromium, or an installed browser with PLAYWRIGHT_CHANNEL=msedge.
"""

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import fakeredis
import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from server import borrowers
from server.app import create_app
from server.sms import send_demo_sms
from server.store import Store

ARTIFACTS = ROOT / "artifacts" / "ui"
SDK = """
window.ElevenLabsClient = { Conversation: { startSession: async (options) => {
  window.__voice = options;
  window.__starts = (window.__starts || 0) + 1;
  if (window.__gate) await window.__gate;
  const id = 'ui_' + crypto.randomUUID();
  return {
    getId: () => id,
    getInputVolume: () => Math.random() * 0.5,
    getOutputVolume: () => Math.random() * 0.7,
    endSession: async () => options.onDisconnect({reason: 'user'}),
  };
}}};
"""
FAKE_MIC = (
    "Object.defineProperty(navigator, 'mediaDevices', "
    "{ value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) } })"
)
DENY_MIC = (
    "() => { navigator.mediaDevices.getUserMedia = async () => "
    "{ throw new DOMException('denied', 'NotAllowedError'); }; }"
)


def assert_fits(page, where):
    for width in [1920, 1440, 1280, 1180, 1024, 860, 768, 560, 390, 320]:
        page.set_viewport_size({"width": width, "height": 900})
        extra = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        assert extra <= 0, f"{where} overflows by {extra}px at {width}px"
    page.set_viewport_size({"width": 1440, "height": 900})


def shot(page, name):
    page.screenshot(path=str(ARTIFACTS / f"{name}.png"), full_page=True, animations="disabled")


def tool(page, name, args):
    return json.loads(page.evaluate(f"window.__voice.clientTools.{name}({json.dumps(args)})"))


def say(page, source, message):
    page.evaluate(f"window.__voice.onMessage({json.dumps({'source': source, 'message': message})})")


def live_call(page, borrower_id, digits):
    page.goto(page.url.split("#")[0] + "#call")
    page.locator(f'[data-id="{borrower_id}"]').click()
    page.locator("#toggle").click()
    expect(page.locator("#toggle")).to_have_text("End call")
    say(page, "ai", "नमस्ते, क्या मेरी बात हो रही है?")
    say(page, "user", "जी हाँ, बोल रहा हूँ।")
    reply = tool(page, "confirm_identity", {"result": "confirmed", "mobile_last4": digits})
    assert reply["status"] == "ok", reply
    expect(page.locator("#gate-identity b")).to_have_text("Passed")


def one_call_at_a_time(context, page, base):
    page.locator('[data-id="B002"]').click()
    page.locator("#toggle").click()
    expect(page.locator("#toggle")).to_have_text("End call")
    other = context.new_page()
    other.goto(base)
    expect(other.locator("#toggle")).to_be_enabled()
    other.locator("#toggle").click()
    expect(other.locator("#error")).to_contain_text("another tab")
    assert not other.evaluate("window.__starts"), "A second voice session was started"
    page.locator("#toggle").click()
    expect(page.locator("#status")).to_have_text("Call ended")
    other.locator("#toggle").click()
    expect(other.locator("#toggle")).to_have_text("End call")
    other.locator("#toggle").click()
    expect(other.locator("#status")).to_have_text("Call ended")
    other.close()

    # A drop while still connecting must not free the screen for a second session.
    page.locator('[data-id="B002"]').click()
    page.evaluate("() => { window.__gate = new Promise((open) => { window.__open = open; }); }")
    started = page.evaluate("window.__starts")
    page.locator("#toggle").click()
    page.wait_for_function(f"window.__starts > {started}")
    page.evaluate("window.__voice.onDisconnect({ reason: 'error' })")
    page.locator("#ruler .pin", has_text="Rahul").dispatch_event("click")
    expect(page.locator("#customer-name")).to_have_text("Priya Sharma")
    expect(page.locator("#toggle")).to_be_disabled()
    page.evaluate("() => { window.__open(); window.__gate = null; }")
    expect(page.locator("#toggle")).to_be_enabled()


def conversation_view(page):
    page.set_viewport_size({"width": 1920, "height": 912})
    page.locator('[data-id="B001"]').click()
    expect(page.locator("#meter")).to_be_hidden()
    page.locator("#toggle").click()
    expect(page.locator("#toggle")).to_have_text("End call")
    expect(page.locator("#meter")).to_be_in_viewport()
    for turn in range(8):
        say(page, "ai" if turn % 2 == 0 else "user", f"Line {turn}: क्या आपको message मिला?")
    page.evaluate("window.__voice.onModeChange({ mode: 'speaking' })")
    expect(page.locator("#speaker")).to_have_text("Saavi")
    expect(page.locator("#status")).to_have_text("Saavi is speaking")
    expect(page.locator(".turn").last).to_be_in_viewport(ratio=1)
    expect(page.locator("#meter")).to_be_in_viewport(ratio=1)
    page.wait_for_timeout(1200)  # let the new rows finish sliding into place
    last = page.locator(".turn").last.bounding_box()
    assert page.locator("#meter").bounding_box()["y"] >= last["y"] + last["height"] - 1
    page.screenshot(path=str(ARTIFACTS / "conversation-1920.png"))
    page.evaluate("window.__voice.onModeChange({ mode: 'listening' })")
    expect(page.locator("#speaker")).to_have_text("Rahul")
    page.locator("#toggle").click()
    expect(page.locator("#status")).to_have_text("Call ended")
    expect(page.locator("#meter")).to_be_hidden()
    page.set_viewport_size({"width": 1440, "height": 900})


def run():
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    base = f"http://127.0.0.1:{sock.getsockname()[1]}"
    store = Store(fakeredis.FakeRedis(decode_responses=True), send_demo_sms, base, borrowers.load())
    server = uvicorn.Server(uvicorn.Config(create_app(store), log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started, "Isolated server did not start"
    errors, checks = [], []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=os.environ.get("PLAYWRIGHT_CHANNEL"))
            context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            context.route(
                "**/vendor/elevenlabs.js",
                lambda route: route.fulfill(content_type="application/javascript", body=SDK),
            )
            context.add_init_script(FAKE_MIC)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))

            page.goto(base)
            expect(page.locator("#customer-name")).to_have_text("Rahul Mehta")
            expect(page.locator("#toggle")).to_be_enabled()
            expect(page.locator(".borrower")).to_have_count(6)
            page.evaluate("document.fonts.ready")
            shot(page, "call-idle")
            assert_fits(page, "Idle call view")
            page.locator('[data-id="B004"]').click()
            expect(page.locator("#due-chip")).to_have_text("12 days overdue")
            expect(page.locator("#language")).to_have_text("English")
            page.get_by_role("button", name="How to test").click()
            expect(page.locator("#info-dialog")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator("#info-dialog")).to_be_hidden()
            checks.append("Queue, borrower selection, guide dialog, no overflow from 320px to 1920px")

            page.goto(base + "/#log")
            expect(page.locator("#log-empty")).to_contain_text("No calls yet")
            checks.append("Empty log says so")

            page.goto(base + "/#call")
            page.locator('[data-id="B001"]').click()
            page.locator("#preview").click()
            expect(page.locator("#preview-pay")).to_be_visible(timeout=16000)
            page.locator("#preview-pay").click()
            expect(page.locator("#status")).to_have_text("Preview complete", timeout=12000)
            expect(page.locator(".turn")).to_have_count(9)
            shot(page, "preview")
            with page.expect_download() as download:
                page.locator("#export").click()
            saved = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
            assert saved["mode"] == "guided_preview" and len(saved["transcript"]) == 9
            assert page.request.get(base + "/api/log").json() == {"calls": []}
            checks.append("Silent preview and download, with nothing written to the server")

            live_call(page, "B001", "4242")
            say(page, "ai", "आपकी EMI 28 तारीख को देय है। Payment link भेज दूँ?")
            say(page, "user", "हाँ, भेज दीजिए।")
            assert tool(page, "send_payment_link", {})["status"] == "sent"
            expect(page.locator("#sms-link")).to_be_visible()
            page.evaluate("window.__voice.onModeChange({ mode: 'speaking' })")
            say(page, "ai", "भेज दिया है। क्या आपको message मिला?")
            expect(page.locator(".event")).to_have_count(2)
            expect(page.locator(".borrower").first).to_be_disabled()
            page.wait_for_timeout(1500)
            shot(page, "call-live")
            assert_fits(page, "Live call view")
            payment = context.new_page()
            payment.goto(base + page.locator("#sms-link").get_attribute("href"))
            expect(payment.locator("#amount")).to_have_text("₹8,450")
            payment.locator("#pay").click()
            expect(payment.locator("#status")).to_have_text("Demo payment complete")
            payment.set_viewport_size({"width": 390, "height": 760})
            shot(payment, "payment")
            payment.close()
            expect(page.locator("#gate-link b")).to_have_text("Paid", timeout=8000)
            page.locator("#toggle").click()
            expect(page.locator("#status")).to_have_text("Call ended")
            expect(page.locator('[data-id="B001"] .tag')).to_have_text("Payment link sent")
            checks.append("Live call: tool bridge, permissions, payment page, queue result")

            one_call_at_a_time(context, page, base)
            checks.append("One voice session per browser, even across tabs or while connecting")

            conversation_view(page)
            checks.append("Conversation and speaker meter are on screen at 1920x912")

            live_call(page, "B004", "7890")
            reply = tool(page, "save_outcome", {"outcome": "cannot_pay", "reason": "job loss"})
            assert reply["status"] == "ok", reply
            page.locator("#toggle").click()
            expect(page.locator("#followup-count")).to_have_text("1")

            page.goto(base + "/#log")
            expect(page.locator("#log-body tr")).to_have_count(6)
            expect(page.locator("#stat-person")).to_have_text("1")
            expect(page.locator("#stat-verified")).to_have_text("2 of 6")
            shot(page, "log")
            assert_fits(page, "Log")
            page.locator('[data-filter="warn"]').click()
            expect(page.locator("#log-body tr")).to_have_count(1)
            page.locator('[data-filter="all"]').click()
            page.locator("#search").fill("rahul")
            expect(page.locator("#log-body tr")).to_have_count(3)
            page.locator("#log-body tr").last.click()
            expect(page.locator("#drawer .timeline")).to_contain_text("Identity verified by mobile number")
            shot(page, "drawer")
            page.keyboard.press("Escape")
            checks.append("Log: totals, filter, search and call drawer")

            page.goto(base + "/#followups")
            expect(page.locator("#followups-open .ticket")).to_have_count(1)
            shot(page, "followups")
            assert_fits(page, "Follow-ups")
            page.get_by_role("button", name="Mark as handled").click()
            expect(page.locator("#followups-empty")).to_be_visible()
            expect(page.locator("#followups-done .ticket")).to_have_count(1)
            expect(page.locator("#followup-count")).to_be_hidden()
            checks.append("Follow-up marked as handled")

            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(base + "/#log")
            shot(page, "log-mobile")
            page.goto(base + "/#call")
            shot(page, "call-mobile")
            page.set_viewport_size({"width": 1440, "height": 900})

            page.reload()
            expect(page.locator("#toggle")).to_be_enabled()
            page.evaluate(DENY_MIC)
            page.locator("#toggle").click()
            expect(page.locator("#error")).to_contain_text("Allow microphone access")
            expect(page.locator("#toggle")).to_be_enabled()
            checks.append("Microphone denial recovers")

            page.route(
                "**/api/config",
                lambda route: route.fulfill(status=503, json={"error": "Redis is not reachable."}),
            )
            page.reload()
            expect(page.locator("#error")).to_contain_text("Redis is not reachable.")
            expect(page.locator("#toggle")).to_be_disabled()
            expect(page.locator("#preview")).to_be_enabled()
            checks.append("Redis outage leaves the silent preview usable")
            page.route("**/api/preview-config", lambda route: route.fulfill(status=503, json={}))
            page.reload()
            expect(page.locator("#customer-name")).to_have_text("Saavi is unavailable")
            expect(page.locator("#preview")).to_be_disabled()
            checks.append("Complete backend failure has a clear error state")
            assert not errors, errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        sock.close()
    print(json.dumps({"checks": checks, "screenshots": str(ARTIFACTS)}, indent=2))


if __name__ == "__main__":
    run()
