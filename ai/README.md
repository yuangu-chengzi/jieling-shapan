# ai/ — Python 多 agent 预演服务

**职责**：无状态推演。LangGraph 编排双方发言、让步核对、方案体检、法条/类案检索；一次推演 = 一个纯函数，不写业务表。

| 入口 | 负责什么 |
|---|---|
| `app/graph.py` | 编排图：intake → speaker_a → audit_a → speaker_b → audit_b → analyst → report |
| `app/negotiate.py` | 角色发言、分析师出方案；流式回调 |
| `app/concession.py` | 让步来源判定（换来的 / 主动给的 / 与底线冲突） |
| `app/plan_check.py` | 方案体检，纯规则、几十毫秒 |
| `app/rag/` | 法条 / 类案检索与引用逐字校验 |
| `app/assistant.py`、`app/case_draft.py` | 解铃助手、从对话建案子 |
| `server.py` | FastAPI HTTP 入口（`/internal/*`） |
| `worker.py` | Redis Stream 队列消费者 |
| `tests/` | 离线回归测试 |

配置从仓库根 `.env` 读；运行方式见根 [README](../README.md)。
