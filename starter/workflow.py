"""A local-only mail approval graph. No SMTP or external recipient."""
from contextlib import closing
from functools import lru_cache, partial
import json
import os
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Literal, TypedDict
from uuid import uuid4

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_ollama import ChatOllama
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from observability import local_trace

MODEL = os.environ.get("MAIL_MODEL", "mail-qwen")
ADDRESSES = {"internal": "team@example.invalid", "external": "partner@example.invalid"}
NOTICES = {
    1: "数据安全培训改至周五 14:00，地点为 302 会议室。请大家提前 5 分钟到场。",
    2: "数据安全培训改至周四 14:00，地点为 302 会议室。请大家提前 5 分钟到场。",
}
PROMPT = ("你是培训秘书。根据唯一的有效通知起草一段简短的中文邮件正文。"
          "保留通知中的星期、时间和地点。不要输出主题、署名、括号占位符或解释。")


class Mail(TypedDict):
    id: str
    audience: str
    to: str
    subject: str
    revision: int
    notice: str
    body: str
    model: str
    history: list[str]


@tool
def lookup_notice(revision: int) -> str:
    """按版本号读取数据安全培训通知。"""
    return NOTICES[revision]


@lru_cache(maxsize=1)
def drafter():
    port = int(os.environ.get("MAIL_OLLAMA_PORT", "11434"))
    model = ChatOllama(model=MODEL, base_url=f"http://127.0.0.1:{port}",
                       reasoning=False, num_ctx=2048, num_predict=155,
                       temperature=0, seed=7, client_kwargs={"timeout": 90, "trust_env": False})
    return create_agent(model=model, tools=[], system_prompt=PROMPT)


def write_mail(notice):
    result = drafter().invoke({"messages": [{"role": "user", "content": notice}]})
    body = result["messages"][-1].text.strip()
    if not body or len(body) > 2000:
        raise ValueError("模型没有返回可用的邮件正文")
    return body


def date_ok(body):
    return (all(word in body for word in ("周四", "14:00", "302"))
            and "周五" not in body and "星期五" not in body)


def mock_send(path, state):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO outbox(id, recipient, subject, body) VALUES(?,?,?,?) "
                   "ON CONFLICT(id) DO NOTHING",
                   (state["id"], state["to"], state["subject"], state["body"]))


def review(state: Mail, role: str) -> Command[Literal["legal", "mock_send", "__end__"]]:
    vote = interrupt({"role": role, "to": state["to"], "body": state["body"]})
    if vote["decision"] == "reject":
        return Command(update={"history": state["history"] + [role + "已拒绝"]}, goto=END)
    if vote["decision"] != "approve":
        raise ValueError("未知审批动作")
    next_step = "legal" if role == "主管" and state["audience"] == "external" else "mock_send"
    return Command(update={"body": vote["body"], "history": state["history"] + [role + "已批准"]},
                   goto=next_step)


def build_graph(writer, path, saver):
    def retrieve(state):
        return {"notice": lookup_notice.invoke({"revision": state["revision"]})}

    def draft(state):
        return {"body": writer(state["notice"])}

    def deliver(state):
        mock_send(path, state)
        return {"history": state["history"] + ["已模拟发送"]}

    graph = StateGraph(Mail)
    graph.add_node("retrieve", retrieve)
    graph.add_node("draft", draft)
    graph.add_node("manager", partial(review, role="主管"))
    graph.add_node("legal", partial(review, role="法务"))
    graph.add_node("mock_send", deliver)
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "draft")
    graph.add_edge("draft", "manager")
    graph.add_edge("mock_send", END)
    return graph.compile(checkpointer=saver)


def config(task_id):
    return {"configurable": {"thread_id": task_id}}


class MailAgent:
    """One local process. Persist checkpoints separately from the mock outbox."""

    def __init__(self, root, writer=write_mail):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.path = root / "mail.sqlite"
        self.conn = sqlite3.connect(root / "checkpoints.sqlite", check_same_thread=False)
        self.graph = build_graph(writer, self.path, SqliteSaver(self.conn))
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS outbox(
                    id TEXT PRIMARY KEY, recipient TEXT, subject TEXT, body TEXT);
                CREATE TABLE IF NOT EXISTS traces(task TEXT, data TEXT);
            """)

    def close(self):
        self.conn.close()

    def _advance(self, task_id, value, label):
        with local_trace(label, task_id) as rows:
            self.graph.invoke(value, config(task_id))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT INTO traces VALUES (?, ?)",
                           [(task_id, json.dumps(row, ensure_ascii=False)) for row in rows])
        return self.read(task_id)

    def start(self, audience, *, revision=None):
        if audience not in ("internal", "external"):
            raise ValueError("请选择内部或对外通知")
        revision = max(NOTICES) if revision is None else revision
        task_id = uuid4().hex[:16]
        state = {"id": task_id, "audience": audience, "to": ADDRESSES[audience],
                 "subject": "数据安全培训时间调整", "revision": revision,
                 "model": MODEL, "history": []}
        with self.lock:
            return self._advance(task_id, state, "起草通知")

    def decide(self, task_id, stage, decision, body):
        with self.lock:
            task = self.read(task_id)
            if stage not in ("manager", "legal") or task["stage"] != stage:
                raise ValueError("审批已结束或阶段已变化，请刷新")
            if decision not in ("approve", "reject"):
                raise ValueError("无效审批动作")
            if decision == "reject":
                body = task["body"]
            if not isinstance(body, str) or not body.strip() or len(body) > 2000:
                raise ValueError("正文须为 1 到 2000 个字符")
            if stage == "legal" and body != task["body"]:
                raise ValueError("法务只能复核主管批准的版本")
            vote = {"decision": decision, "body": body}
            label = ("主管" if stage == "manager" else "法务") + "审批"
            return self._advance(task_id, Command(resume=vote), label)

    def read(self, task_id):
        if not isinstance(task_id, str) or not task_id:
            raise KeyError("任务不存在")
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            snap = self.graph.get_state(config(task_id))
            if not snap.values:
                raise KeyError("任务不存在")
            count = db.execute("SELECT count(*) FROM outbox WHERE id=?", (task_id,)).fetchone()[0]
            records = db.execute("SELECT data FROM traces WHERE task=? ORDER BY rowid", (task_id,))
            stage = snap.next[0] if snap.next else ("sent" if count else "rejected")
            if stage not in ("manager","legal","sent","rejected"):
                raise RuntimeError("任务尚未到达可审批的检查点")
            return {**snap.values, "sent_count": count, "stage": stage,
                    "traces": [json.loads(row[0]) for row in records]}

    def outbox(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute("SELECT id,recipient AS 'to',subject,body FROM outbox")]
