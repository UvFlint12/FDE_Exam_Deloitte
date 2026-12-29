import json
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import agent
from app.agent import build_graph
from app.server import PAGE, create_app
from tests.test_agent import FakeModel


@pytest.fixture(autouse=True)
def log(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "LOG", tmp_path / "answers.jsonl")


def client(script=("Hi.",)):
    return TestClient(create_app(build_graph(FakeModel(script))), base_url="http://127.0.0.1:8000")


def chat(c, message="Hello", session=None):
    return c.post("/chat", json={"session": session or str(uuid4()), "message": message})


def lines(response):
    return [json.loads(line) for line in response.text.splitlines()]


def test_chat_streams_steps_then_answer():
    r = chat(client(["call:unmet_demand SFO", "About [[t1.SFO.middle]]."]), "Unmet demand at SFO?")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    step, answer = lines(r)
    assert step["type"] == "step" and answer["type"] == "answer"
    assert re.match(r"\w{3} \d{4} to \w{3} \d{4}", answer["evidence"][0]["period"])


def test_sessions_do_not_share_facts():
    c, first = client(["call:unmet_demand SFO", "[[t1.SFO.middle]]", "[[t1.SFO.middle]]", "[[t1.SFO.middle]]"]), str(uuid4())
    assert not lines(chat(c, session=first))[-1]["fallback"]
    assert lines(chat(c))[-1]["fallback"]


def test_bad_session_id_is_422():
    assert chat(client(), session="../../etc").status_code == 422


def test_foreign_host_header_is_refused():
    assert client().get("/", headers={"host": "evil.example"}).status_code == 400
    assert client().get("/", headers={"host": "localhost:8000"}).status_code == 200


def test_form_post_from_another_site_is_refused():
    body = json.dumps({"session": str(uuid4()), "message": "Hello"})
    assert client().post("/chat", content=body, headers={"content-type": "text/plain"}).status_code == 422


def test_missing_key_gives_a_clear_message(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("MODEL", raising=False)
    r = chat(TestClient(create_app(), base_url="http://127.0.0.1:8000"))
    assert r.status_code == 200
    [line] = lines(r)
    assert line["type"] == "error" and "ANTHROPIC_API_KEY" in line["text"] and ".env" in line["text"]


def test_page_never_uses_innerhtml():
    page = PAGE.read_text()
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", page)
    assert not re.search(r"<(script|link|img)[^>]+(src|href)=", page)    # nothing is loaded from outside


def test_page_has_the_four_sample_questions():
    page = client().get("/").text
    for word in ("New England", "Santa Ana", "Anchorage", "SFO"):
        assert word in page
