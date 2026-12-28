"""Run two offline LangSmith experiments on the same four approval paths."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from jinja2 import Environment, FileSystemLoader, select_autoescape

from observability import score_cases
from workflow import MailAgent, date_ok, write_mail


CASES = [
    {"name": name, "inputs": {"audience": audience, "votes": votes},
     "outputs": {"stage": "sent" if count else "rejected", "sent_count": count, "date_ok": True}}
    for name, audience, votes, count in [
        ("内部 · 主管拒绝", "internal", ["reject"], 0),
        ("内部 · 主管批准", "internal", ["approve"], 1),
        ("对外 · 法务拒绝", "external", ["approve", "reject"], 0),
        ("对外 · 两级批准", "external", ["approve", "approve"], 1),
    ]
]


def run_one(agent, inputs, revision=None):
    result = agent.start(inputs["audience"], revision=revision)
    for vote in inputs["votes"]:
        if result["sent_count"] != 0:
            raise AssertionError("写入发件箱早于审批完成")
        result = agent.decide(result["id"], result["stage"], vote, result["body"])
    send_runs = sum(row["name"] == "mock_send" for row in result["traces"])
    if send_runs != result["sent_count"]:
        raise AssertionError("发送节点次数与发件箱记录数不一致")
    return {"id": result["id"], "revision": result["revision"], "stage": result["stage"],
            "sent_count": result["sent_count"], "send_runs": send_runs,
            "date_ok": date_ok(result["body"]), "body": result["body"],
            "trace_ids": [row["id"] for row in result["traces"]]}


def compare(writer=write_mail):
    with TemporaryDirectory() as folder, closing(MailAgent(folder, writer)) as agent:
        old = score_cases(CASES, lambda inputs: run_one(agent, inputs, revision=1))
        new = score_cases(CASES, lambda inputs: run_one(agent, inputs))
    return old, new


def save_report(old, new, folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scores.json").write_text(
        json.dumps({"v1": old, "v2": new}, ensure_ascii=False, indent=2), encoding="utf-8")
    env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                      autoescape=select_autoescape())
    html = env.get_template("report.html").render(old=old, new=new, pairs=list(zip(old, new)))
    (folder / "report.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    a, b = compare()
    for name, rows in [("V1 旧通知", a), ("V2 最新通知", b)]:
        print(name, "通过", sum(r["passed"] for r in rows), "/", len(rows))
        for row in rows:
            actual = row["actual"]
            print(row["name"], "发送", actual.get("send_runs"), "次 |", actual.get("body"))
    save_report(a, b, Path("report"))
    print("详见 report/report.html 和 report/scores.json")
    if not all(r["passed"] for r in b):
        raise SystemExit("当前流程未通过全部用例，请查看 report/scores.json")
