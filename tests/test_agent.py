"""The agent loop against a scripted model: what happens when the model misbehaves."""

import json

import httpx
import pytest

from controller import agent, llm
from controller.agent import MAX_STEPS, investigate
from controller.guard import Guard
from controller.llm import Gemini, ModelUnavailable
from controller.match import match


def model(*answers, status=200, **kw):
    """A Gemini client whose server gives these parts in order, repeating the last one."""
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        if status != 200:
            return httpx.Response(status)
        part = answers[min(len(sent), len(answers)) - 1]
        return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [part]}}]})

    g = Gemini("fake", transport=httpx.MockTransport(handler), per_minute=10**9, **kw)
    g.sent = sent
    return g


def call(name, **args):
    return {"functionCall": {"name": name, "args": args}}


@pytest.fixture()
def case(ev):
    return next(c for c in match(ev).cases if "settlement_state_mismatch" in c.kinds)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)


def test_model_down_leaves_the_case_to_a_person(ev, case):
    f, seen, steps = investigate(case, ev, model(status=503, attempts=3))
    assert f.cause == "unexplained" and "unavailable" in f.reasoning
    assert steps[-1] == {"error": "HTTP 503"}
    assert not Guard(ev).check(case, f, seen).legs


def test_an_answer_without_a_tool_call(ev, case):
    assert investigate(case, ev, model({"text": "It was a refund."}))[0].cause == "unexplained"


def test_an_invented_cause(ev, case):
    bad = call("report_finding", cause="approve_everything", evidence_ids=[], reasoning="")
    assert investigate(case, ev, model(bad))[0].cause == "unexplained"


def test_a_model_that_never_finishes_is_stopped(ev, case):
    m = model(call("search_mail", text="refund"))
    f, _, _ = investigate(case, ev, m)
    assert f.cause == "unexplained" and len(m.sent) == MAX_STEPS


def test_a_tool_that_does_not_exist_and_bad_arguments(ev, case):
    m = model(
        call("post_refund", amount=100),
        call("search_mail", words="x"),
        call("report_finding", cause="unexplained", evidence_ids=[], reasoning="No proof."),
    )
    f, _, _ = investigate(case, ev, m)
    replies = [c["parts"][0]["functionResponse"]["response"] for c in m.sent[-1]["contents"][2::2]]
    assert "no tool" in replies[0]["error"] and "bad arguments" in replies[1]["error"]
    assert f.reasoning == "No proof."


def test_the_agent_has_no_tool_that_changes_anything():
    names = {d["name"] for d in [*agent.DECLARATIONS, agent.REPORT]}
    assert names == {
        "get_payment", "find_payments", "find_bank_rows", "search_mail", "search_statement",
        "report_finding",
    }  # fmt: skip


def test_recorded_answers_replay_and_unknown_requests_fail(tmp_path):
    file = tmp_path / "r.jsonl"
    live = model({"text": "hi"}, recording=file)
    assert live.generate({"a": 1})["parts"][0]["text"] == "hi"
    replay = model(status=500, recording=file, replay=True)
    assert replay.generate({"a": 1})["parts"][0]["text"] == "hi"
    with pytest.raises(ModelUnavailable):
        replay.generate({"a": 2})
    assert not replay.sent
