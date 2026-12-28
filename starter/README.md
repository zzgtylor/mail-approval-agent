# 邮件审批 Agent

用一封改期通知练习检索、起草、暂停、恢复、驳回和回归评估。数据是虚构的。示例在本机运行，只往 SQLite 写模拟发件记录，不连接真实邮箱。LangSmith 使用 Python SDK 本地模式，无需 API Key。

## 准备

实测环境为 macOS、Python 3.12.14、Ollama 0.40.21。需要安装 [Python 3.12](https://www.python.org/downloads/) 和 [Ollama](https://ollama.com/download)。首次安装依赖和下载模型需要网络。下面的命令在解压出的 `starter` 目录内运行，使用 macOS 终端。请留出约 3 GB 空间。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m pytest -q
```

测试用固定的起草函数覆盖工作流，默认无需模型。实测 15 项通过。LangSmith SDK 可能提示 ast.Str 弃用及 upload_runs 仍在测试中。

## 导入模型

启动 Ollama，运行 `ollama list` 确认服务可用。如果没有启动桌面应用，可在单独的终端运行 `ollama serve`。本文将 [Qwen 官方 GGUF 权重](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF) 导入为 `mail-qwen`。同名模型若已存在且需要保留，请使用新名称，并在运行应用和评估的终端都设置 `export MAIL_MODEL=你的模型名`。

```bash
file=Qwen3-0.6B-Q8_0.gguf
rev=23749fefcc72300e3a2ad315e1317431b06b590a
curl -fL --retry 3 -C - -o "$file" \
  "https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/$rev/$file"
echo "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031  $file" | shasum -a 256 -c -
```

文件约 639 MB，下载中断可重跑同一条 curl 命令续传。只在校验输出 `OK` 后导入。模型文件与 `Modelfile` 要在同一层目录。

```bash
ollama create mail-qwen -f Modelfile
python app.py
```

默认应用地址为 http://127.0.0.1:18876 。`GET /health` 只检查本地 Web 服务。点击「生成草稿」才会调用本机模型。首次加载模型时请稍候。

## 复现

1. 选择「对外通知」，生成草稿。核对原文 V2、周四、14:00、302 和发件箱 0 封。
2. 主管在正文末尾补一句话，点「批准并转法务」。等到「待法务审批」后按 Ctrl+C 停止服务，重新执行 `python app.py`，刷新原浏览器的同一地址。已提交的改稿和审批阶段应保留。未提交的编辑不会持久化。
3. 法务点「批准并模拟发送」，展开「LangSmith SDK 本地记录」，应有一次 `mock_send` 和一条发件记录。
4. 点「新建案例」，再走一次对外流程，这次让法务拒绝。当前任务应为 0 条发件记录，无 `mock_send`。拒绝会结束任务。
5. 改选「内部通知」，主管直接决定是否模拟发送。这里用同一个页面演示两个角色，没有登录和权限隔离。

另开一个终端进入同一 `starter` 目录，运行真实模型评估。它会用独立临时数据库运行 8 次起草，覆盖包内 `report/` 的两份示例报告，不会改动网页上的任务。

```bash
source .venv/bin/activate
python compare.py
open report/report.html
```

故意指定旧通知时，四条路径的正文均写周五。默认读取最新版本时，四条路径均写周四。判分同时要求日期关键词、终态、发件数正确。实测 V1 为 0/4、V2 为 4/4。模型、硬件或写法变化都可能影响结果。查看 `report/scores.json` 可逐项对照 `actual` 和 `expected`。若 V2 未全部通过，程序保存报告后以非零状态退出。

## 代码入口

- `workflow.py` 包含两版通知、本地模型、图、审批规则、状态恢复与模拟发件箱。
- `observability.py` 读取 LangSmith 的本地运行树并调用 `evaluate(upload_results=False)`。
- `app.py` 与 `templates/index.html` 负责单机操作界面。
- `compare.py` 定义四条审批路径和新旧通知对照。`templates/report.html` 负责展示。
- `tests/` 检查拒绝、修改、重启、重复与并发提交、无网络追踪及评分。

本机 Ollama 默认端口为 11434，自定义端口可在两个终端设置 `export MAIL_OLLAMA_PORT=端口号`。应用端口用 `MAIL_PORT` 设置。`MAIL_DATA` 指定应用数据目录，默认在 `starter/data/`。检查点和模拟发件箱保存明文，勿输入真实内容或共享数据库。不要对外开放开发服务器。真实投递还需用户身份、审批授权、内容版本绑定、服务商幂等与投递回执核对。

[LangChain Agents](https://docs.langchain.com/oss/python/langchain/agents) · [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [LangSmith 本地评估](https://docs.langchain.com/langsmith/local)
