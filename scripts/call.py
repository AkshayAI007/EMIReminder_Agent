"""Start a browser call with one borrower.

Run the worker first (`uv run python -m lumen_agent.main dev`), then:

    uv run python scripts/call.py B003

It prints a link that opens the call in the browser. The agent joins as soon as you do and
speaks first. Each run uses a fresh room, so every call starts clean.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from datetime import timedelta
from urllib.parse import urlencode

from dotenv import load_dotenv
from livekit import api

from lumen_agent.data_store import load_seeds


def main() -> None:
    load_dotenv()
    ids = [s.borrower_id for s in load_seeds()]
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("borrower_id", choices=ids)
    args = parser.parse_args()

    url = os.environ.get("LIVEKIT_URL")
    key = os.environ.get("LIVEKIT_API_KEY")
    secret = os.environ.get("LIVEKIT_API_SECRET")
    if not (url and key and secret):
        sys.exit("Set LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET in .env first.")

    room = f"lumen-{args.borrower_id}-{secrets.token_hex(3)}"
    token = (
        api.AccessToken(key, secret)
        .with_identity(f"borrower-{args.borrower_id}")
        .with_name("Borrower")
        .with_ttl(timedelta(hours=1))
        .with_grants(api.VideoGrants(room_join=True, room=room))
    )
    agent_name = os.environ.get("LUMEN_AGENT_NAME", "")
    if agent_name:  # explicit dispatch, when the worker registered under a name
        token = token.with_room_config(
            api.RoomConfiguration(
                agents=[
                    api.RoomAgentDispatch(
                        agent_name=agent_name,
                        metadata=json.dumps({"borrower_id": args.borrower_id}),
                    )
                ]
            )
        )
    jwt = token.to_jwt()
    meet = "https://meet.livekit.io/custom?" + urlencode({"liveKitUrl": url, "token": jwt})
    print(f"Room: {room}\n")
    print(f"Open in the browser:\n{meet}\n")
    print("Or paste into the Agents Playground (agents-playground.livekit.io, manual connect):")
    print(f"  URL:   {url}\n  Token: {jwt}")


if __name__ == "__main__":
    main()
