# 邮件审批 Agent

用一封培训改期通知练习 LangChain 起草、LangGraph 人工审批和 LangSmith 本地追踪与评估。

[下载示例与实测报告（ZIP）](https://github.com/zzgtylor/mail-approval-agent/releases/download/v1.0.0/mail-agent.zip) · [安装及运行说明](starter/README.md) · [实测数据](starter/report/scores.json)

解压后进入 `starter` 目录。使用 Python 3.12 和 Ollama，首次安装时需单独下载模型。无需 API Key。收件人均为虚构地址，发送只写入本机 SQLite。这个教学示例没有用户登录与角色鉴权，请勿连接真实邮箱或向公网开放。

| 验证路径 | 预期发件数 |
| --- | ---: |
| 内部通知，主管拒绝 | 0 |
| 内部通知，主管批准 | 1 |
| 对外通知，主管批准后法务拒绝 | 0 |
| 对外通知，两级批准 | 1 |

运行 `python compare.py` 可在同一份通知的两个版本上检查四条路径。结果只反映这组测试用例。
