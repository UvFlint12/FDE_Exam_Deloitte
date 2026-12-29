"""Local web server: the chat page and a streaming /chat endpoint."""
import json
import os
from functools import cache
from pathlib import Path
from uuid import UUID

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.agent import DEFAULT_MODEL, ask, build_graph, make_model

PAGE = Path(__file__).parent / "static" / "index.html"
# The page may only talk to this server, so nothing in an answer can send data elsewhere.
POLICY = "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'"


class Question(BaseModel):
    session: UUID
    message: str


def create_app(graph=None) -> FastAPI:
    app = FastAPI(title="Airport Investment Intelligence Agent")
    # Refusing other host names stops a web page elsewhere from reaching this server under its own name.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @cache
    def get_graph():
        return graph or build_graph(make_model(os.environ.get("MODEL") or DEFAULT_MODEL))

    @app.get("/")
    def page():
        return FileResponse(PAGE, headers={"Content-Security-Policy": POLICY})

    @app.post("/chat")
    def chat(q: Question):
        def events():
            try:
                ready = get_graph()
            except ValueError as e:    # no key, or an unknown model name
                yield {"type": "error", "text": f"{e}. Then restart the server."}
                return
            yield from ask(ready, str(q.session), q.message)

        return StreamingResponse((json.dumps(e, ensure_ascii=False) + "\n" for e in events()),
                                 media_type="application/x-ndjson")

    return app


if __name__ == "__main__":
    load_dotenv()
    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
