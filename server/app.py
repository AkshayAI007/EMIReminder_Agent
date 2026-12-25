"""Local backend for the Lumen Finance demo.  Run: uv run python -m server.app"""

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import redis
from dotenv import load_dotenv
from fastapi import Body, FastAPI, Request
from fastapi import Path as UrlPath
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from server import borrowers
from server.rules import TOOLS, outcome_record
from server.sms import send_demo_sms
from server.store import INDIA, NoFollowUp, NotFound, Store

ROOT = Path(__file__).parent.parent
PORT = 8000
BASE_URL = f"http://127.0.0.1:{PORT}"
ID = r"^[A-Za-z0-9_-]{1,80}$"
ConvId = Annotated[str, UrlPath(pattern=ID)]
log = logging.getLogger(__name__)


class StartCall(BaseModel):
    conversation_id: str = Field(pattern=ID)
    borrower_id: str = Field(pattern=ID)


class EndCall(BaseModel):
    reason: Literal["agent", "customer", "error", "tab_closed"]


def read_json(name: str) -> dict:
    path = ROOT / "data" / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def log_outcome(record: dict):
    with (ROOT / "data" / "outcomes.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")


def create_app(store: Store) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != f"http://{request.headers.get('host')}":
            return JSONResponse({"error": "Not allowed."}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"  # or a browser keeps running the previous page files
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(redis.RedisError)
    def redis_failed(request, error):
        log.error("Redis failed: %s", type(error).__name__)  # the message could contain the address
        return JSONResponse({"error": "Redis is not reachable."}, 503)

    @app.exception_handler(NotFound)
    def not_found(request, error):
        return JSONResponse({"error": "Not found or expired."}, 404)

    @app.exception_handler(NoFollowUp)
    def no_follow_up(request, error):
        return JSONResponse({"error": "This call does not need a follow-up."}, 409)

    @app.get("/api/config")
    def config():
        store.ping()
        today = datetime.now(INDIA).date()
        return {
            "agents": read_json("agents.json").get("agents", {}),
            "borrowers": [borrowers.details(b, today) for b in store.borrowers.values()],
        }

    @app.get("/api/preview-config")
    def preview_config():
        """Keep the silent walkthrough available when the live store is unreachable."""
        today = datetime.now(INDIA).date()
        return {"borrowers": [borrowers.details(b, today) for b in store.borrowers.values()]}

    @app.get("/api/log")
    def call_log():
        return {"calls": store.list_calls()}

    @app.post("/api/calls/{conv_id}/handled")
    def handled(conv_id: ConvId):
        return {"handled_at": store.mark_handled(conv_id)}

    @app.post("/api/calls")
    def start(body: StartCall):
        store.start_call(body.conversation_id, body.borrower_id)
        return {"status": "ok"}

    @app.get("/api/calls/{conv_id}")
    def state(conv_id: ConvId):
        call = store.get_call(conv_id)
        return {"call": call, "events": store.events(conv_id), "record": outcome_record(call)}

    @app.post("/api/calls/{conv_id}/tools/{tool}")
    def tool(conv_id: ConvId, tool: str, args: Annotated[dict, Body()]):
        if tool not in TOOLS:
            raise NotFound(tool)
        return store.run_tool(conv_id, tool, args)

    @app.post("/api/calls/{conv_id}/end")
    def end(conv_id: ConvId, body: EndCall):
        store.end_call(conv_id, body.reason)
        return {"status": "ok"}

    @app.get("/api/links/{token}")
    def link(token: ConvId):
        found = store.get_link(token)
        return {k: found[k] for k in ("customer", "amount", "status")}

    @app.post("/api/links/{token}/pay")
    def pay(token: ConvId):
        return {"status": store.pay_link(token)["status"]}

    @app.get("/pay/{token}")
    def pay_page(token: ConvId):
        return FileResponse(ROOT / "web" / "pay.html")

    app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
    return app


def main():
    import uvicorn

    load_dotenv(ROOT / ".env")
    url = (os.getenv("REDIS_URL") or "").strip()
    if not url:
        sys.exit("REDIS_URL is missing from .env")
    client = redis.from_url(
        url, decode_responses=True, socket_timeout=5, socket_connect_timeout=5, health_check_interval=30
    )
    try:
        client.ping()
    except redis.RedisError as error:
        sys.exit(f"Could not connect to Redis ({type(error).__name__}). Check REDIS_URL in .env")
    print(f"Open {BASE_URL}")
    store = Store(client, send_demo_sms, BASE_URL, borrowers.load(), log_outcome)
    uvicorn.run(create_app(store), host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
