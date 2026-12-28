
from app import create_app
from workflow import MailAgent


def test_local_endpoints(tmp_path):
    client=create_app(MailAgent(tmp_path,lambda s:s)).test_client()
    assert client.get("/health").json["ok"]
    assert client.get("/api/task/missing").status_code==404
    assert client.post("/api/start",json={"audience":"bogus"}).status_code==400
    assert client.post("/api/start",json={"audience":"internal"},headers={"Origin":"https://example.org"}).status_code==403
    task=client.post("/api/start",json={"audience":"external"}).json
    assert task["stage"]=="manager"
    assert client.get("/api/task/"+task["id"]).json["sent_count"]==0
    vote={"id":task["id"],"stage":"manager","decision":"reject","body":task["body"]}
    assert client.post("/api/decide",json=vote).json["stage"]=="rejected"
    assert client.post("/api/decide",json=vote).status_code==400
    assert client.post("/api/decide",json=[]).status_code==400
