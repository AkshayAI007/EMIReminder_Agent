"""Transcripts and per-turn latency for recent voice calls, from ElevenLabs' own turn timings. Uses no credits.

uv run python evals/latency.py            the last 12 calls to the two demo agents
uv run python evals/latency.py conv_...   only these calls
"""

import json
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent.parent
NAMES = {
    "convai_ttf_audio_since_silence": "Customer stops -> Saavi heard",
    "convai_turn_silence_before_initiation": "  silence before replying starts",
    "convai_llm_service_ttf_sentence": "  LLM first sentence",
    "convai_tts_service_ttfb": "  speech synthesis first byte",
}


def cli(*args):
    command = ["npx.cmd" if sys.platform == "win32" else "npx", "-y", "@elevenlabs/cli@1.21.0", "agents"]
    done = subprocess.run(
        [*command, *args, "--format", "json"],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    return json.loads(done.stdout)


def main():
    ids = sys.argv[1:]
    if not ids:
        ours = json.loads((ROOT / "data" / "agents.json").read_text(encoding="utf-8"))["agents"].values()
        calls = cli("conversations", "list", "--page-size", "12")["conversations"]
        ids = [c["conversation_id"] for c in calls if c["agent_id"] in ours and c["call_duration_secs"] > 15]
    with ThreadPoolExecutor(4) as pool:
        calls = list(pool.map(lambda i: cli("conversations", "get", "--conversation-id", i), ids))
    values = {name: [] for name in NAMES}
    waits = {"after a tool or language switch": [], "straight reply": []}
    for conv_id, call in zip(ids, calls, strict=True):
        print(f"\n## {conv_id} ({call['metadata']['call_duration_secs']} s)")
        seen, after_tool = set(), False
        for index, turn in enumerate(call["transcript"]):
            if turn["role"] == "user":
                after_tool = False
            for key, item in ((turn.get("conversation_turn_metrics") or {}).get("metrics") or {}).items():
                # Skip the greeting, which answers nobody, and timings repeated on a turn's tool row.
                if index == 0 or key not in values or (key, item["elapsed_time"]) in seen:
                    continue
                seen.add((key, item["elapsed_time"]))
                values[key].append(item["elapsed_time"])
                if key == "convai_ttf_audio_since_silence":
                    kind = "after a tool or language switch" if after_tool else "straight reply"
                    waits[kind].append(item["elapsed_time"])
            after_tool = after_tool or bool(turn.get("tool_calls"))
            tools = ", ".join(t["tool_name"] for t in turn.get("tool_calls") or [])
            if turn.get("message") or tools:
                cut = " [interrupted]" if turn.get("interrupted") else ""
                print(
                    f"{turn['time_in_call_secs']:>4}s {turn['role']}: {turn.get('message') or f'({tools})'}{cut}"
                )
    print()
    for key, found in [*((NAMES[k], v) for k, v in values.items()), *waits.items()]:
        if found:
            p90 = sorted(found)[min(len(found) - 1, int(0.9 * len(found)))]
            print(f"{key:36} n={len(found):3} median {statistics.median(found):.2f} s  p90 {p90:.2f} s")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
