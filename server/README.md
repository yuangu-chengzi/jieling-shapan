# server/ — Java 控制面（唯一写者）

**职责**：业务状态的唯一写者。案子、方案版本、预演状态、任务结果都只由 Java 落库；对外提供 REST API，并 serve `web/dist` 静态前端。

| 包 | 负责什么 |
|---|---|
| `web/` | REST 控制器：案件、方案、预演、任务、助手、健康检查 |
| `service/` | 业务编排、job 落库、并发写（`jobLocks`、乐观锁、409 复核）、分叉 / 敏感度结果 |
| `domain/` | JPA 实体：案子、方案、预演 |
| `repo/` | Spring Data 仓库 |
| `client/` | 调 Python `/internal/*`（NDJSON / SSE），带状态码的 `PythonHttpException` |
| `config/` | 种子数据、静态目录、跨域等配置 |

数据源 profile：`dev`（文件版 H2）、`mysql`、`postgres`（云端 RDS）。启动方式见根 [README](../README.md)。
