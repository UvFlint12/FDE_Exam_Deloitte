import json
import re
import socket
import time
from threading import Event, Thread
from uuid import uuid4

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from langchain_core.tracers import LangChainTracer
from langsmith import tracing_context

from app import agent
from app.agent import DEFAULT_MODEL
from app.server import PAGE, create_app
from app.scoring import WEIGHTS
from app.tools import GROUPS
from tests.test_agent import FakeModel


@pytest.fixture(autouse=True)
def log(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "LOG", tmp_path / "answers.jsonl")


def client(script=("Hi.",), **models):
    """Every model plays the same script, unless it is named: opus=FakeModel(...)."""
    fakes = {f"claude-{k}-5-6": m for k, m in models.items()}
    return TestClient(create_app(lambda name: fakes.get(name) or FakeModel(script)), base_url="http://127.0.0.1:8000")


def chat(c, message="Hello", session=None, **more):
    return c.post("/chat", json={"session": session or str(uuid4()), "message": message} | more)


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
    r = chat(TestClient(create_app(), base_url="http://127.0.0.1:8000"))
    assert r.status_code == 200
    [line] = lines(r)
    assert line["type"] == "error" and "ANTHROPIC_API_KEY" in line["text"] and ".env" in line["text"]


# ---------- choice of model ----------

def test_model_can_change_in_the_middle_of_a_chat():
    c = client(sonnet=FakeModel(["call:unmet_demand SFO", "[[t1.SFO.middle]]"]),
               opus=FakeModel(["Opus: [[t1.SFO.middle]]"]))
    s = str(uuid4())
    first = lines(chat(c, session=s))[-1]["text"]
    assert lines(chat(c, session=s, model="claude-opus-5-6"))[-1]["text"] == f"Opus: {first}"


def test_only_the_models_in_the_menu_are_accepted():
    assert chat(client(), model="claude-fable-5-2").status_code == 422
    page = PAGE.read_text()
    assert re.findall(r'<option value="(.+?)"', page) == [DEFAULT_MODEL, "claude-opus-5-6"]    # the first is chosen
    assert "daily budget" in page


def test_page_knows_every_recommendation():
    page = PAGE.read_text()
    assert [label for label in GROUPS if f'"{label}":' not in page] == []


# ---------- live weights ----------

def test_sliders_rank_again_with_the_same_filter_and_without_a_model():
    c = client(["call:rank_airports {\"states\": [\"MA\", \"ME\"]}", "[[t1.BOS.score]]"])
    evidence = lines(chat(c))[-1]["evidence"][0]
    assert evidence["controls"] == {"states": ["MA", "ME"], "airports": None, "size": "all", "limit": 10,
                                    "weights": WEIGHTS}
    r = c.post("/rank", json=evidence["controls"] | {"weights": dict.fromkeys(WEIGHTS, 50)})
    assert r.status_code == 200 and r.json()["controls"]["weights"] == dict.fromkeys(WEIGHTS, 25)
    assert {row[0] for row in r.json()["table"]["rows"]} == {row[0] for row in evidence["table"]["rows"]}
    assert "Change" in r.json()["table"]["columns"]
    assert "[[" not in " ".join(r.json()["caveats"] + r.json()["assumptions"])


@pytest.mark.parametrize("weights", [dict.fromkeys(WEIGHTS, 0), {"growth": -5}, {"noise": 1}, {"growth": "x"}])
def test_bad_slider_weights_are_refused(weights):
    r = client().post("/rank", json={"weights": weights})
    assert r.status_code == 400 and r.json()["text"]


def test_slider_moves_are_not_traced(monkeypatch):
    """The judge in LangSmith scores every top-level trace, and each score costs money."""
    traced = []
    monkeypatch.setattr(LangChainTracer, "_start_trace", lambda self, run: traced.append(run.name))
    with tracing_context(enabled=True):
        assert client().post("/rank", json={}).status_code == 200
    assert traced == []


def test_page_has_a_slider_for_every_weight():
    page = PAGE.read_text()
    assert [w for w in WEIGHTS if f"{w}:" not in page] == []


# ---------- usage limits ----------

USAGE = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}    # $0.006 for one reply


class SlowModel(FakeModel):
    """Waits for `go` before each reply."""

    def __init__(self, script):
        super().__init__(script, USAGE)
        self.asked, self.go = Event(), Event()

    def invoke(self, *args, **kwargs):
        self.asked.set()
        assert self.go.wait(5)
        return super().invoke(*args, **kwargs)


def test_second_question_waits_for_the_first_answer():
    slow = SlowModel(["First.", "Second."])
    c, replies = client(sonnet=slow), []
    first = Thread(target=lambda: replies.append(lines(chat(c))[-1]))
    first.start()
    assert slow.asked.wait(5)
    [refused] = lines(chat(c, model="claude-opus-5-6"))    # another chat and another model, but the same user
    assert refused["type"] == "error" and "previous question" in refused["text"]
    slow.go.set()
    first.join()
    assert replies[0]["text"] == "First." and lines(chat(c))[-1]["text"] == "Second."


def test_daily_budget_covers_all_chats(monkeypatch):
    monkeypatch.setenv("DAILY_BUDGET_USD", "0.01")
    model = FakeModel(["One.", "Two.", "Three."], USAGE)
    c = client(sonnet=model)
    assert [round(lines(chat(c))[-1]["used_usd"], 3) for _ in range(2)] == [.006, .012]
    [refused] = lines(chat(c))
    assert refused["type"] == "error" and "budget" in refused["text"] and len(model.seen) == 2


def test_failed_question_counts_what_it_cost():
    c = client(sonnet=FakeModel(["call:unmet_demand SFO", TimeoutError()], USAGE))
    failed = lines(chat(c))[-1]
    assert failed["type"] == "error" and failed["used_usd"] == pytest.approx(.006)


def test_unexpected_error_does_not_lock_the_user_out(monkeypatch):
    monkeypatch.setattr("app.server.ask", lambda *a: 1 / 0)
    c = client()
    for _ in range(2):
        assert "went wrong" in lines(chat(c))[-1]["text"]


def test_closing_the_page_neither_stops_the_question_nor_its_cost():
    slow = SlowModel(["call:unmet_demand SFO", "[[t1.SFO.middle]]", "Again [[t1.SFO.middle]]"])
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(create_app(lambda name: slow), log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [s]})
        thread.start()
        url, body = f"http://127.0.0.1:{s.getsockname()[1]}/chat", {"session": str(uuid4()), "message": "Hello"}
        with httpx.stream("POST", url, json=body):
            assert slow.asked.wait(5)    # the page closes here, before the first reply
        slow.go.set()
        for _ in range(50):
            answer = json.loads(httpx.post(url, json=body).text.splitlines()[-1])
            if "previous question" not in answer["text"]:
                break
            time.sleep(.05)
        server.should_exit = True
        thread.join()
    assert answer["text"].startswith("Again") and answer["used_usd"] == pytest.approx(3 * .006)


# ---------- the page ----------

def test_page_never_uses_innerhtml():
    page = PAGE.read_text()
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", page)
    assert not re.search(r"<(script|link|img)[^>]+(src|href)=", page)    # nothing is loaded from outside


def test_page_has_the_four_sample_questions():
    page = client().get("/").text
    for word in ("New England", "Santa Ana", "Anchorage", "SFO"):
        assert word in page
