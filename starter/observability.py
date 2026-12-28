"""从内存中的 LangSmith 运行树和评测结果生成本地摘要。"""

from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from uuid import uuid4

import langsmith as ls
from langsmith.run_trees import RunTree
from langsmith.schemas import Example


@contextmanager
def _offline() -> Iterator[ls.Client]:
    # LangGraph 的回调仍可能调用客户端。关闭上传采样和后台线程，禁用 HTTP 地址。
    client = ls.Client(
        api_url="offline://local", api_key="", auto_batch_tracing=False,
        tracing_sampling_rate=0,
    )
    with closing(client), ls.tracing_context(enabled="local", client=client, parent=False):
        yield client


def _walk(run: RunTree) -> Iterator[RunTree]:
    yield run
    for child in run.child_runs:
        yield from _walk(child)


@contextmanager
def local_trace(name: str, thread_id: str) -> Iterator[list[dict]]:
    """退出时只保留节点名、耗时和关联 ID，省略邮件正文。"""
    rows = []
    with _offline(), ls.trace(name, metadata={"thread_id": thread_id}) as root:
        try:
            yield rows
        finally:
            root.end()
            for run in _walk(root):
                rows.append({
                    "name": run.name,
                    "ms": (run.end_time - run.start_time).total_seconds() * 1000,
                    "id": str(run.id),
                    "parent_run_id": str(run.parent_run_id) if run.parent_run_id else None,
                    "thread_id": thread_id,
                })


def matches(outputs, reference_outputs) -> bool:
    fields = {"stage": str, "sent_count": int, "date_ok": bool}
    return all(
        type(outputs.get(key)) is kind
        and type(reference_outputs.get(key)) is kind
        and outputs[key] == reference_outputs[key]
        for key, kind in fields.items()
    )


def score_cases(cases: list[dict], target: Callable[[dict], dict]) -> list[dict]:
    if not cases:
        return []
    examples = [
        Example(
            id=uuid4(), inputs=case["inputs"], outputs=case.get("outputs") or {},
            metadata={"name": case["name"]},
        )
        for case in cases
    ]
    rows = []
    with _offline() as client:
        results = ls.evaluate(
            target, data=examples, evaluators=[matches], client=client,
            upload_results=False, max_concurrency=0,
        )
        for result in results:
            run, example = result["run"], result["example"]
            scores = result["evaluation_results"]["results"]
            rows.append({
                "name": example.metadata["name"],
                "actual": run.outputs or {},
                "expected": example.outputs,
                "passed": not run.error and len(scores) == 1 and scores[0].score is True,
            })
    return rows
