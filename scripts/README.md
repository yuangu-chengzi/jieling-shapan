# scripts/ — 工程脚本

**职责**：启动、部署、回归、实验、截图；不是产品运行时的一部分。

| 脚本 | 负责什么 |
|---|---|
| `run_java.py` | 本地启动 Java（`dev` / `mysql` / `postgres` profile） |
| `deploy.py` | 打包上传到 ECS，重启 `jieling-py` / `jieling-worker` / `jieling-java` |
| `shot.py` | 无头 Chrome 截图与页面操作 |
| `stability.py` | 稳定性实验（3 案 × 3 次） |
| `concession_eval.py` | 让步可信度 / 越界率实验 |
| `fetch_statutes.py`、`fetch_other_laws.py`、`fetch_eval_corpus.py` | 法条与评测语料抓取 |
| `eval_*.py` | 方案体检、法条检索、方案 vs 判决等评测 |
| `test_concession.py` 等 | 体检规则与让步核对的回归用例 |
| `archive/` | 旧原型脚本，仅作历史记录 |

运行环境与命令见根 [README](../README.md)；云端部署见 [docs/部署指南.md](../docs/部署指南.md)。
