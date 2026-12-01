# 旧原型脚本（仅作历史记录，不再维护）

这些脚本在 2026-12 的遗留治理里从 `ai/` 和 `scripts/` 移到这里。
它们依赖的旧模块（`app/store.py`、`app/simulate.py`、`app/translate.py`）
和旧 Python `/api/*` 已经删除，**按原样不能直接运行**。

保留是为了答辩时能回答「这个数字是怎么算出来的」——脚本里记录了当时的
提示词、流程和判定方式。要复现旧实验，需要从 Git 历史里取回对应的模块。

| 脚本 | 原来做什么 |
|---|---|
| `run_simulation.py` | 旧版逐条预演（simulate 时代） |
| `run_cases.py` | 批量跑案子，产出实验数据 |
| `run_translate.py` | 「把敌意翻译成在意」的单句分析 |
| `stability_test.py` | 稳定性实验（同一输入多次采样） |
| `show_one_case.py` | 打印一个案子的翻译 + 预演结果 |
| `test_api_sim.py` | 旧 `/api/simulate` 的接口冒烟 |
| `test_persistence.py` | 旧 `/api` 的持久化检查 |
| `backtest/` | 历史调解文书回测 |

当前产品的入口在 `README.md`；新脚本请放回 `scripts/`，不要再往这里加。
