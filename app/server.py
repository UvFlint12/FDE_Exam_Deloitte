"""Local web server: the chat page, a streaming /chat endpoint, and /rank for the weight sliders."""
import json
import logging
import os
from functools import cache
from pathlib import Path
from queue import SimpleQueue
from threading import Thread
from typing import Literal
from uuid import UUID

import truststore
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from langgraph.checkpoint.memory import InMemorySaver
from langsmith import tracing_context
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.agent import DEFAULT_MODEL, ask, build_graph, for_page, make_model, run_tool
from app.limits import Limits

PAGE = Path(__file__).parent / "static" / "index.html"
# The page may only talk to this server, so nothing in an answer can send data elsewhere.
POLICY = "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'"


class Question(BaseModel):
    session: UUID
    message: str
    model: Literal["claude-sonnet-5-6", "claude-opus-5-6"] = DEFAULT_MODEL


def reply(events) -> StreamingResponse:
    return StreamingResponse((json.dumps(e, ensure_ascii=False) + "\n" for e in events),
                             media_type="application/x-ndjson")


def create_app(models=make_model) -> FastAPI:
    app = FastAPI(title="Airport Investment Intelligence Agent")
    # Refusing other host names stops a web page elsewhere from reaching this server under its own name.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    limits, memory = Limits(float(os.environ.get("DAILY_BUDGET_USD") or 1)), InMemorySaver()

    @cache
    def graph_for(model: str):
        return build_graph(models(model), memory)

    @app.get("/")
    def page():
        return FileResponse(PAGE, headers={"Content-Security-Policy": POLICY})

    @app.post("/rank")
    def rank(inputs: dict):
        """The ranking again with other weights. No model, so no cost, no budget and no lock."""
        with tracing_context(enabled=False):    # a judge in LangSmith would score every slider move, at a cost
            done = run_tool({"name": "rank_airports", "args": inputs, "id": "rank"}, 1)
        if not done.artifact:
            return JSONResponse({"text": done.content.removeprefix("ERROR: ")}, 400)
        return for_page(done.artifact)

    @app.post("/chat")
    def chat(q: Question, request: Request):
        user = request.client.host    # shortcut: one network address is one user, use the login once there is one
        try:
            graph = graph_for(q.model)
        except ValueError as e:    # no key
            return reply([{"type": "error", "text": f"{e}. Then restart the server."}])
        if refusal := limits.start(user):
            return reply([{"type": "error", "text": refusal}])
        events = SimpleQueue()

        def work():
            """Runs apart from the response, so a closed page neither stops the question nor hides its cost."""
            last = {"type": "error", "text": "Something went wrong. Please send your question again.", "cost_usd": None}
            try:
                for event in ask(graph, str(q.session), q.message):
                    if event["type"] == "step":
                        events.put(event)
                    else:
                        last = event
            except Exception:
                logging.exception("The question failed")
            finally:
                used = limits.finish(user, last["cost_usd"])
                events.put(last | {"used_usd": used, "budget_usd": limits.budget})
                events.put(None)

        Thread(target=work, daemon=True).start()
        return reply(iter(events.get, None))

    return app


if __name__ == "__main__":
    load_dotenv()
    # Use the certificates the system trusts. LangSmith's client has its own list, which fails behind a company proxy.
    truststore.inject_into_ssl()
    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
