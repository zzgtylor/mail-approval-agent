"""Loopback-only tutorial server, one process, fictional recipients."""
import os
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from workflow import MailAgent


def create_app(agent):
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=32000, TRUSTED_HOSTS=["127.0.0.1", "localhost"])
    app.json.ensure_ascii = False

    @app.before_request
    def same_origin():
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                return jsonify(error="仅允许同源操作"), 403
            if not isinstance(request.get_json(silent=True), dict):
                return jsonify(error="需要 JSON 对象"), 400

    @app.errorhandler(ValueError)
    def bad_request(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(KeyError)
    def missing(_):
        return jsonify(error="任务不存在"), 404

    @app.get("/")
    def home():
        return render_template("index.html")

    @app.get("/health")
    def health():
        return jsonify(ok=True, mode="local-only")

    @app.get("/api/task/<task_id>")
    def get_task(task_id):
        return jsonify(agent.read(task_id))

    @app.post("/api/start")
    def start():
        try:
            return jsonify(agent.start(request.json.get("audience")))
        except (ValueError, KeyError):
            raise
        except Exception as exc:
            app.logger.warning("Draft failed (%s)", type(exc).__name__)
            return jsonify(error="起草失败，请检查 Ollama 服务、MAIL_MODEL 和模型下载状态。"), 503

    @app.post("/api/decide")
    def decide():
        data = request.json
        return jsonify(agent.decide(data.get("id"), data.get("stage"),
                                    data.get("decision"), data.get("body")))

    return app


if __name__ == "__main__":
    location = os.getenv("MAIL_DATA", str(Path(__file__).resolve().parent / "data"))
    agent = MailAgent(location)
    try:
        create_app(agent).run(host="127.0.0.1", port=int(os.getenv("MAIL_PORT", "18876")),
                             debug=False, use_reloader=False)
    finally:
        agent.close()
