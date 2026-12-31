import json
import re

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app import agent
from app.agent import ask, build_graph, make_model


class FakeModel:
    """Plays a script: "call:<tool> <arguments>", a draft, or an exception to raise."""

    def __init__(self, script, usage=None):
        self.script, self.seen, self.usage = list(script), [], usage

    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, messages, *args, **kwargs):
        self.seen.append(list(messages))
        item = self.script.pop(0) if len(self.script) > 1 or self.script[0] != "loop" else "call:unmet_demand SFO"
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, AIMessage):
            return item
        calls = []
        if item.startswith("call:"):
            name, args = item[5:].split(" ", 1)
            if not args.startswith("{"):
                args = json.dumps({"airports": args.split(",")} if name == "airport_metrics" else {"airport": args})
            calls, item = [{"name": name, "args": json.loads(args), "id": f"call{len(self.seen)}"}], ""
        return AIMessage(item, tool_calls=calls, usage_metadata=self.usage,
                         response_metadata={"model_name": "claude-opus-5-6"})


@pytest.fixture(autouse=True)
def log(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "answers.jsonl"
    monkeypatch.setattr(agent, "LOG", path)
    return path


def run(script, question):
    return list(ask(build_graph(FakeModel(script)), "s", question))


def history(graph):
    return graph.get_state({"configurable": {"thread_id": "s"}}).values["messages"]


# ---------- answers ----------

def test_answer_fills_slots_and_shows_evidence():
    ev = run(["call:airport_metrics LAX,SNA", "LAX has [[t1.LAX.late]] late."], "Compare LA and Santa Ana")
    assert ev[0] == {"type": "step", "text": "Compared LAX, SNA"}
    assert ev[-1]["type"] == "answer" and "[[" not in ev[-1]["text"] and "%" in ev[-1]["text"]
    assert ev[-1]["evidence"][0]["table"]["rows"]
    assert not ev[-1]["fallback"] and ev[-1]["rejected_drafts"] == 0


def test_evidence_texts_have_their_values():
    ev = run(["call:long_haul_share ANC", "Cargo is [[t1.ANC.cargo]]."], "Long haul at Anchorage?")
    shown = ev[-1]["evidence"][0]
    texts = shown["assumptions"] + shown["caveats"]
    assert texts and not [t for t in texts if "[[" in t]
    assert any("6 hours" in t for t in texts)


def test_what_if_keeps_both_scores():
    ev = run(['call:rank_airports {"airports": ["SFO"]}',
              'call:rank_airports {"airports": ["SFO"], "weights": {"growth": 200}}',
              "Before [[t1.SFO.score]], after [[t2.SFO.score]]."], "What if growth mattered most?")
    before, after = re.findall(r"\d+ out of 100", ev[-1]["text"])
    assert before != after


def test_slots_in_tool_texts_can_be_copied_as_they_are():
    model = FakeModel(["call:long_haul_share ANC", "Done."])
    list(ask(build_graph(model), "s", "Long haul at Anchorage?"))
    sent = json.loads(model.seen[1][-1].content)
    slots = re.findall(r"\[\[(.+?)\]\]", " ".join(sent["assumptions"] + sent["caveats"]))
    assert slots and set(slots) <= set(sent["facts"])


def test_follow_up_shows_evidence_it_refers_to():
    g = build_graph(FakeModel(["call:unmet_demand SFO", "[[t1.SFO.middle]].", "Again [[t1.SFO.middle]].", "Bye."]))
    list(ask(g, "s", "Unmet demand at SFO?"))
    assert len(list(ask(g, "s", "Say it again"))[-1]["evidence"]) == 1
    assert list(ask(g, "s", "Thanks"))[-1]["evidence"] == []


# ---------- drafts that fail the check ----------

def test_typed_number_gets_one_retry():
    model = FakeModel(["call:unmet_demand SFO", "About 3 million.", "About [[t1.SFO.middle]]."])
    ev = list(ask(build_graph(model), "s", "Unmet demand at SFO?"))
    assert not ev[-1]["fallback"] and ev[-1]["rejected_drafts"] == 1
    assert isinstance(model.seen[-1][-1], HumanMessage) and "3" in model.seen[-1][-1].text


def test_wrong_recommendation_gets_one_retry():    # its table does not show the rating, so only the check can help
    ev = run(["call:unmet_demand SFO", "SFO is a strong candidate.", "SFO is rated [[t1.SFO.recommendation]]."],
             "Should we build at SFO?")
    assert ev[-1]["rejected_drafts"] == 1 and "solve the other limit first" in ev[-1]["text"]


def test_typed_number_gets_one_retry_then_fallback():
    ev = run(["call:unmet_demand SFO", "About 3 million.", "Still 3 million."], "Unmet demand at SFO?")
    assert ev[-1]["fallback"] and "3 million" not in ev[-1]["text"] and ev[-1]["evidence"]
    assert ev[-1]["rejected_drafts"] == 2


def test_fallback_without_figures_does_not_promise_any():
    ev = run(["About 3 million.", "Still 3 million."], "Unmet demand at SFO?")
    assert ev[-1]["fallback"] and ev[-1]["evidence"] == [] and "figures below" not in ev[-1]["text"]


@pytest.mark.parametrize("meta", [{"stop_reason": "max_tokens"}, {"finish_reason": "MAX_TOKENS"}])
def test_answer_that_was_cut_off_is_not_shown(meta):
    ev = run([AIMessage("Boston is a", response_metadata=meta), "Boston is a candidate."], "Boston?")
    assert ev[-1]["text"] == "Boston is a candidate."


# ---------- failures ----------

def test_vendor_failure_then_next_question_works(log):
    g = build_graph(FakeModel(["call:unmet_demand SFO", TimeoutError("secret detail"), "Fine now."]))
    failed = list(ask(g, "s", "Unmet demand at SFO?"))[-1]
    assert failed["type"] == "error" and "secret" not in failed["text"]
    # The name, so that a wrong key does not look like a broken app. The cause can also be our own code.
    assert failed["text"].startswith("The question failed (TimeoutError)")
    assert list(ask(g, "s", "Hello?"))[-1]["text"] == "Fine now."
    assert json.loads(log.read_text().splitlines()[0])["error"] == "TimeoutError"


def test_tool_error_is_sent_back_to_the_model():
    model = FakeModel(["call:airport_metrics LHR", "That airport is outside the data."])
    ev = list(ask(build_graph(model), "s", "How is Heathrow?"))
    reply = model.seen[1][-1]
    assert isinstance(reply, ToolMessage) and "ERROR" in reply.content and "LHR" in reply.content
    assert ev[-1]["evidence"] == [] and [e["type"] for e in ev] == ["answer"]


def test_unexpected_tool_exception_still_answers_the_call(monkeypatch):
    def broken(*args):
        raise RuntimeError("private path")
    monkeypatch.setattr("app.tools.estimate_unmet", broken)
    model = FakeModel([AIMessage("", tool_calls=[
        {"name": "unmet_demand", "args": {"airport": "SFO"}, "id": "a"},
        {"name": "no_such_tool", "args": {}, "id": "b"},
        {"name": "long_haul_share", "args": {"airport": "ANC"}, "id": "c"}]), "Sorry."])
    assert list(ask(build_graph(model), "s", "SFO?"))[-1]["text"] == "Sorry."
    replies = [m for m in model.seen[1] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in replies] == ["a", "b", "c"]
    assert [m.content.startswith("ERROR") for m in replies] == [True, True, False]
    assert "private path" not in replies[0].content


def test_tool_limit():
    model = FakeModel(["loop"])
    ev = list(ask(build_graph(model), "s", "Keep going"))
    assert ev[-1]["fallback"] and len(ev[-1]["evidence"]) == 6
    assert "limit" in model.seen[-1][-1].content and len(model.seen) == 8


# ---------- limits on questions ----------

def test_long_or_empty_question_is_refused_without_a_model_call():
    model = FakeModel(["Hi."])
    g = build_graph(model)
    for question in ("x" * 1001, "   "):
        ev = list(ask(g, "s", question))
        assert [e["type"] for e in ev] == ["error"]
    assert model.seen == [] and history(g) == []
    assert list(ask(g, "s", "x" * 1000))[-1]["text"] == "Hi."


def test_number_of_questions_is_limited():
    model = FakeModel(["Hi."] * 60)
    g = build_graph(model)
    for _ in range(50):
        assert list(ask(g, "s", "Hello"))[-1]["type"] == "answer"
    before = len(history(g))
    assert list(ask(g, "s", "Hello"))[-1]["type"] == "error"
    assert len(model.seen) == 50 and len(history(g)) == before
    assert list(ask(g, "other", "Hello"))[-1]["type"] == "answer"


# ---------- log and cost ----------

def test_log_has_cost_and_tools_but_not_the_question(log):
    usage = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}
    ev = list(ask(build_graph(FakeModel(["call:unmet_demand SFO", "Ok."], usage)), "s", "My private question"))
    line = json.loads(log.read_text())
    assert ev[-1]["cost_usd"] == pytest.approx(2 * (1000 * 4 + 100 * 20) / 1e6) == line["cost_usd"]
    assert line["tools"] == [{"name": "unmet_demand", "args": {"airport": "SFO"}}]
    assert line["model"] == "claude-opus-5-6" and line["fallback"] is False and line["error"] is None
    assert "private question" not in log.read_text()


def test_cost_of_cached_tokens():
    usage = {"input_tokens": 10_000, "output_tokens": 0, "total_tokens": 10_000,
             "input_token_details": {"cache_read": 6000, "cache_creation": 0, "ephemeral_5m_input_tokens": 3000}}
    reply = AIMessage("Hi", usage_metadata=usage, response_metadata={"model_name": "claude-opus-5-6"})
    assert agent.cost([reply]) == pytest.approx((1000 * 4 + 6000 * .20 + 3000 * 5) / 1e6)


def test_cost_is_unknown_for_a_model_without_a_price():
    usage = {"input_tokens": 10, "output_tokens": 10, "total_tokens": 20}
    assert agent.cost([AIMessage("Hi", usage_metadata=usage, response_metadata={"model_name": "new"})]) is None


def test_log_that_cannot_be_written_does_not_lose_the_answer(tmp_path, monkeypatch):
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(agent, "LOG", tmp_path / "file" / "answers.jsonl")
    assert run(["Ok."], "Hello")[-1]["text"] == "Ok."


# ---------- the real model client ----------

def test_make_model_ignores_proxy_setting(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    model = make_model("claude-opus-5-6")
    assert str(model._client.base_url).rstrip("/") == "https://api.anthropic.com"
    assert model.max_tokens == 4000 and model.max_retries == 2
    assert model._get_request_payload([HumanMessage("Hi")])["cache_control"] == {"type": "ephemeral"}


def test_make_model_gemini_and_unknown(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    assert "gemini-3.5-flash-lite" in make_model("gemini-3.5-flash-lite").model
    with pytest.raises(ValueError, match="gpt"):
        make_model("gpt-9")


@pytest.mark.parametrize("name", ["claude-sonnet-5-6", "gemini-helium"])
def test_every_vendor_runs_at_the_same_effort(monkeypatch, name):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    assert make_model(name).reasoning_effort == "medium"


def test_missing_key_is_explained(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        make_model("claude-opus-5-6")
