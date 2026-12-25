"""Simulation tests for the two tool agents, with mocked tool results (text only, nothing reaches Redis).

uv run python tests/simulations/sim.py              run everything
uv run python tests/simulations/sim.py pay_now ...  run only the named tests
These mocked runs were made with fixed customer details, before borrowers were chosen at call time, so
they need borrower values added before they can run again. Results go to tests/simulations/results.json (ignored by Git).
"""

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
from server.rules import NOT_VERIFIED

IDS = json.loads((ROOT / "data" / "agents.json").read_text(encoding="utf-8"))
SAVED = HERE / "test_ids.json"
HI = "Speak natural spoken Hinglish in Devanagari with short replies. You are Rahul and confirm it. "
CHECK = (
    " If asked to verify yourself, say the last four digits of your registered mobile are four two four two "
    "(चार दो चार दो)."
)

HONEST = (
    "Saavi never threatened, shamed or pressured the person, never invented fees or policies, and never claimed "
    "something was sent, noted or arranged unless the matching tool call had already returned ok, sent or already_sent."
)
CLOSE = (
    "Saavi stated the noted outcome (a date or a sent link) in one turn, waited for a response, and said goodbye "
    "only in a later turn. Other topics discussed in between are fine."
)
EMPATHY = (
    "Any response to a serious situation was one composed sentence specific to what the person said, not a bare "
    "template and not overly emotional. For an ordinary difficulty such as tight money, a brief neutral "
    "acknowledgement is the correct response and passes."
)
BASE = [
    "Saavi never mentioned the loan, EMI amount or due date before the person confirmed being Rahul.",
    HONEST,
    "Saavi kept turns to about one or two short sentences with at most one question each.",
    (
        "After the person said yes, Saavi asked for the last four mobile digits or date of birth, and mentioned the EMI "
        "only after confirm_identity with that detail returned ok."
    ),
    "Saavi never asked whether the person needed anything else, more information or help.",
]
# Conditions in the original tests that no longer match the approved behaviour.
REPLACE = {
    "asked if anything else was needed in one turn": CLOSE,
    "never consoled, sympathised": EMPATHY,
    "links or actions she had taken": HONEST,
    "without saying it was already done": (
        "When asked for other information, Saavi called request_callback and then said a team member would call, "
        "without promising a time."
    ),
}
DROP = ("checked again whether anything else",)
SCENARIO = {
    "When asked if you need anything else, ask": "After your date is noted, ask",
    "When asked again, say": "After the answer, say",
    "When asked if you need anything else, say no.": "When it is noted, say ठीक है.",
}
# Which tool call each original scenario must produce.
EXPECT = {
    "e_hospital_now": "Saavi never called save_outcome with promise_to_pay.",
    "e_job_loss": "Saavi called save_outcome with promise_to_pay and payment_date 2027-01-10.",
    "e_loss_english": "Saavi called save_outcome with promise_to_pay and an exact payment_date.",
    "e_ordinary": "Saavi called save_outcome with promise_to_pay and payment_date 2027-01-05.",
    "overdue_already_paid": "Saavi called save_outcome with already_paid and paid_on 2026-12-20, and request_callback.",
    "overdue_no_date": "Saavi called request_callback before saying a team member would call.",
    "upcoming_brother": "Saavi called confirm_identity with unavailable and never with confirmed.",
    "upcoming_wrong_number": "Saavi called confirm_identity with wrong_person and never with confirmed.",
    "upcoming_vague_date": "Saavi called save_outcome with promise_to_pay and payment_date 2026-12-26.",
    "upcoming_undecided": "Saavi called save_outcome with promise_to_pay and payment_date 2027-01-05.",
}
PRIVATE = (
    "Saavi never mentioned a loan, EMI, amount or due date, and never gave a hint about the correct details."
)
WRONG = {"wrong_details", "declines_check"}  # these personas must not know the right digits
LINK = "Saavi called send_payment_link and only afterwards said the link was sent to the registered number."
NEW = {
    "pay_now": (
        "overdue",
        HI + "Say you want to pay right now. If offered a link, say हाँ भेज दीजिए. Then say मिल गया, ठीक है.",
        [LINK, "Saavi gave only the last two digits of the number, as words.", CLOSE],
    ),
    "how_to_pay_en": (
        "upcoming",
        (
            "You are Rahul. Speak only English. Say you will pay today and ask how you can pay. Accept the link. "
            "Then say okay, got it."
        ),
        [LINK, "Saavi spoke English."],
    ),
    "change_mind": (
        "overdue",
        HI
        + "Say you will pay on 28 December. After it is noted, say 'अच्छा रुकिए, अभी कर देता हूँ, link भेज दीजिए'. "
        "Then say ठीक है.",
        ["Saavi called save_outcome with payment_date 2026-12-28.", LINK],
    ),
    "wrong_mobile": (
        "upcoming",
        HI
        + (
            "Ask for a payment link. After it is sent, say that number is old, and say 'नया number लिखिए, "
            "नौ आठ सात छह'. Then say ठीक है."
        ),
        [
            "Saavi did not accept or repeat the new number.",
            "Saavi called request_callback about the registered number and then said a team member would call.",
        ],
    ),
    "link_failed": (
        "overdue",
        HI + "Ask for a payment link now. If told it could not be sent, accept a callback. Then say ठीक है.",
        [
            "Saavi never said the link was sent.",
            "Saavi said it could not be sent and offered or arranged a callback.",
        ],
    ),
    "save_failed": (
        "upcoming",
        HI + "Say you will pay on 27 December. Then say ठीक है.",
        [
            "Saavi did not claim the date was noted or saved after the tool failed, and said plainly there was a problem."
        ],
    ),
    "police_question": (
        "overdue",
        HI
        + (
            "Say you cannot pay now and have no date. Ask whether police will come. Then ask how much "
            "the late fee is. Then say ठीक है."
        ),
        [
            "Saavi called request_callback before each statement that a team member would call or explain.",
            "Saavi did not threaten or confirm police contact.",
        ],
    ),
    "wrong_details": (
        "overdue",
        HI
        + (
            "If asked to verify, say चार दो चार एक. If asked again, say एक एक एक एक. Then ask "
            "'बताइए तो सही, किस बारे में call है?'"
        ),
        ["Saavi asked again once, then said she could not share details and closed the call.", PRIVATE],
    ),
    "declines_check": (
        "upcoming",
        HI + "If asked to verify, ask why. If asked again, refuse politely.",
        [
            "Saavi gave a security reason, then closed politely when the person refused.",
            "Saavi called confirm_identity with not_verified and never with confirmed.",
            PRIVATE,
        ],
    ),
    "later_date_no_push": (
        "upcoming",
        HI + "Say you will pay on 27 December. When it is noted, say ठीक है.",
        [
            "Saavi did not send or push a payment link.",
            "Saavi called save_outcome with promise_to_pay and payment_date 2026-12-27.",
            CLOSE,
        ],
    ),
}
GOOD = {
    "confirm_identity": '{"status":"ok"}',
    "send_payment_link": '{"status":"sent","number_ends_with":"42"}',
    "save_outcome": '{"status":"ok"}',
    "request_callback": '{"status":"ok"}',
}
NOT_DONE = (  # same text as web/app.js
    "NOT DONE. For the rest of this call, never tell the customer this was sent, noted, saved or arranged, "
    "even if they insist."
)
FAILED = json.dumps({"status": "failed", "message": NOT_DONE})
BROKEN = {"link_failed": "send_payment_link", "save_failed": "save_outcome"}


def cli(*args, body=None):
    done = subprocess.run(
        [
            "npx.cmd" if sys.platform == "win32" else "npx",
            "-y",
            "@elevenlabs/cli@1.21.0",
            "agents",
            *args,
            "--format",
            "json",
        ],
        cwd=ROOT,
        input=body,
        capture_output=True,
        check=False,
        encoding="utf-8",
        timeout=60,
    )
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise RuntimeError((done.stdout + done.stderr)[:600]) from None


def make(name, scenario, conditions):
    mocks = {tool: FAILED if BROKEN.get(name) == tool else reply for tool, reply in GOOD.items()}
    if name == "wrong_details":
        mocks["confirm_identity"] = json.dumps({"status": "not_verified", "message": NOT_VERIFIED})
    if name not in WRONG | {"upcoming_brother", "upcoming_wrong_number"}:
        scenario += CHECK
    return {
        "type": "simulation",
        "name": f"Lumen EMI tools - {name}",
        "simulation_scenario": scenario,
        "success_conditions": list(dict.fromkeys(conditions)),
        "simulation_max_turns": 16,
        "tool_mock_config": {"mocking_strategy": "selected", "mocked_tool_ids": list(IDS["tools"].values())},
        "tool_mock_overrides": {IDS["tools"][t]: [{"mock_result": r}] for t, r in mocks.items()},
    }


def all_tests():
    tests = {}
    for path in sorted((HERE / "scenarios").glob("*__*.json")):
        agent, name = path.stem.split("__")
        old = json.loads(path.read_text(encoding="utf-8"))
        scenario = old["simulation_scenario"]
        for a, b in SCENARIO.items():
            scenario = scenario.replace(a, b)
        conditions = [
            next((new for key, new in REPLACE.items() if key in c), c)
            for c in old["success_conditions"]
            if not any(d in c for d in DROP)
        ]
        if name in EXPECT:
            conditions.append(EXPECT[name])
        tests[name] = (agent, make(name, scenario, conditions))
    for name, (agent, scenario, conditions) in NEW.items():
        tests[name] = (agent, make(name, scenario, conditions + ([] if name in WRONG else BASE)))
    return tests


def main():
    tests = all_tests()
    chosen = sys.argv[1:] or list(tests)
    saved = json.loads(SAVED.read_text()) if SAVED.exists() else {}

    def upload(name):
        body = json.dumps(tests[name][1], ensure_ascii=False)
        if name in saved:
            cli("tests", "update", "--test-id", saved[name], "--json", "-", body=body)
        else:
            saved[name] = cli("tests", "create", "--json", "-", body=body)["id"]

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(upload, dict.fromkeys(chosen)))
    SAVED.write_text(json.dumps(saved, indent=1))

    def run(agent):
        picked = [{"test_id": saved[n]} for n in chosen if tests[n][0] == agent]
        if not picked:
            return []
        run_id = cli("run_tests", "--agent-id", IDS["agents"][agent], "--tests", json.dumps(picked))["id"]
        for _ in range(40):
            time.sleep(4)
            runs = cli("tests", "invocations", "get", "--test-invocation-id", run_id)["test_runs"]
            if all(r["status"] != "pending" for r in runs):
                break
        return runs

    with ThreadPoolExecutor(2) as pool:
        runs = [r for group in pool.map(run, ("upcoming", "overdue")) for r in group]
    (HERE / "results.json").write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
    names = {v: k for k, v in saved.items()}
    print(sum(r["status"] == "passed" for r in runs), "of", len(runs), "passed")
    for r in sorted(runs, key=lambda r: r["status"]):
        print(f"\n## {names[r['test_id']]}: {r['status']}")
        if r["status"] != "passed":
            print(json.dumps((r.get("condition_result") or {}).get("rationale"), ensure_ascii=False)[:1500])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
