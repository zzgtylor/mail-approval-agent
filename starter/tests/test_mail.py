from concurrent.futures import ThreadPoolExecutor

import pytest

from workflow import MailAgent, mock_send, date_ok


def writer(text):
    return f"各位好，{text}请准时参加。"


@pytest.fixture
def agent(tmp_path):
    return MailAgent(tmp_path, writer)


def act(a, task, decision="approve", body=None):
    return a.decide(task["id"], task["stage"], decision, task["body"] if body is None else body)


def test_reject_never_sends(agent):
    task = agent.start("internal")
    assert task["stage"] == "manager" and task["sent_count"] == 0
    assert "周四" in task["body"] and "周五" not in task["body"]
    final = act(agent, task, "reject")
    assert final["stage"] == "rejected" and final["sent_count"] == 0
    assert agent.outbox() == []
    with pytest.raises(ValueError):
        act(agent, task)
    assert agent.outbox() == []


def test_amend_restart_and_duplicate(agent, tmp_path):
    a = agent.start("internal")
    b = MailAgent(tmp_path, writer)
    assert b.read(a["id"])["body"] == a["body"]
    changed = "大家好！周四 14:00，302 会议室。"
    result = act(b, a, body=changed)
    assert result["sent_count"] == 1 and result["stage"] == "sent"
    assert b.outbox()[0]["body"] == changed
    with pytest.raises(ValueError):
        act(agent, a)
    assert len(agent.outbox()) == 1


def test_external_needs_legal_and_reject_is_final(agent):
    draft = agent.start("external")
    legal = act(agent, draft)
    assert legal["stage"] == "legal" and legal["sent_count"] == 0
    with pytest.raises(ValueError):
        act(agent, draft)
    assert act(agent, legal, "reject")["sent_count"] == 0
    assert agent.outbox() == []


def test_legal_cannot_rewrite_approved_copy(agent):
    task = act(agent, agent.start("external"))
    with pytest.raises(ValueError):
        act(agent, task, body="改动已批准内容")
    assert agent.outbox() == []
    assert act(agent, task)["stage"] == "sent"
    assert agent.outbox()[0]["to"] == "partner@example.invalid"


def test_invalid_inputs_fail_closed(agent):
    with pytest.raises(ValueError):
        agent.start("private")
    with pytest.raises(KeyError):
        agent.read("nonexistent")
    task = agent.start("internal")
    for vote, body in [("skip", "test"), ("approve", "  "), ("approve", "a" * 2001)]:
        with pytest.raises(ValueError):
            act(agent, task, vote, body)
    assert not agent.outbox()


def test_consistent_ledger(agent,tmp_path):
    draft=agent.start("internal")
    def click(_):
        try:
            return act(agent,draft)["stage"]
        except ValueError:
            return "stale"
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(click,[0,1])) == ["sent","stale"]
    assert len(agent.outbox()) == 1
    mock_send(tmp_path / "mail.sqlite",draft)
    assert len(agent.outbox()) == 1


def test_date_check_rejects_conflicts():
    assert date_ok("周四 14:00，302 会议室")
    for body in ["周四 14:00 301","星期五 14:00，302","周四或周五 14:00 302","周四 15:00 302"]:
        assert not date_ok(body)
