import socket
from uuid import UUID

import langsmith as ls
import pytest
import requests
from langgraph.graph import END, START, StateGraph

from observability import local_trace, score_cases


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    attempts = []

    def block(*args, **kwargs):
        attempts.append("network")
        raise AssertionError("Unexpected network access")

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setattr(requests.Session, "send", block)
    monkeypatch.setattr(socket, "getaddrinfo", block)
    monkeypatch.setattr(socket.socket, "connect", block)
    yield
    assert not attempts


def test_trace_contains_real_graph_and_traceable_runs():
    @ls.traceable
    def compose(text):
        return str(ls.get_current_run_tree().id)

    graph = StateGraph(str)
    graph.add_node("draft", lambda text: compose(text))
    graph.add_edge(START, "draft")
    graph.add_edge("draft", END)
    with local_trace("mail", "mail-7") as rows:
        compose_id = graph.compile().invoke("正文不应出现在摘要中")

    assert [r["name"] for r in rows] == ["mail", "LangGraph", "draft", "compose"]
    assert rows[-1]["id"] == compose_id
    assert [r["parent_run_id"] for r in rows] == [None] + [r["id"] for r in rows[:-1]]
    assert all(UUID(r["id"]) and r["thread_id"] == "mail-7" for r in rows)
    assert all(isinstance(r["ms"], float) and r["ms"] >= 0 for r in rows)
    assert "正文" not in str(rows)


def test_trace_preserves_exception_and_restores_context():
    parent = ls.get_current_run_tree()
    with pytest.raises(ValueError):
        with local_trace("mail", "mail-8") as rows:
            raise ValueError("stop")
    assert rows[0]["name"] == "mail"
    assert ls.get_current_run_tree() is parent


def test_scores_use_three_fields_and_keep_order_even_after_an_error():
    expected = {"stage": "sent", "sent_count": 1, "date_ok": True}
    variants = {
        "rejected": {**expected, "stage": "rejected"},
        "duplicate": {**expected, "sent_count": 2},
        "bad_date": {**expected, "date_ok": False},
        "missing": {"stage": "sent", "sent_count": 1},
        "wrong_type": {**expected, "sent_count": True},
        "crash": None,
        "success": {**expected, "extra": "ok"},
    }
    cases = [
        {"name": name, "inputs": {"index": name}, "outputs": expected}
        for name in variants
    ]

    def target(inputs):
        result = variants[inputs["index"]]
        if result is None:
            raise ValueError("test error")
        return result

    rows = score_cases(cases, target)
    assert [r["name"] for r in rows] == list(variants)
    assert [r["passed"] for r in rows] == [False] * 6 + [True]
    assert rows[-1] == {
        "name": "success",
        "actual": variants["success"],
        "expected": expected,
        "passed": True,
    }


def test_missing_on_both_sides_cannot_pass():
    case = {"name": "missing", "inputs": {}, "outputs": {"stage": "rejected"}}
    assert score_cases([case], lambda _: {"stage": "rejected"})[0]["passed"] is False
    assert score_cases([], lambda _: {}) == []
