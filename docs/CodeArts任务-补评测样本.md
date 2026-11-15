# 任务说明：把评测样本从 14 份扩到 100+ 份

> 交给 CodeArts 执行的任务书。**范围写死，别扩大。**
> 项目：`D:\agent-project\jieling-shapan`

---

## 一、背景（一句话）

这个项目用「法官在判决书里援引了哪条法条」当作法条检索的标答。
现在只有 **14 份**判决，样本太小——**一次名次翻转就能让平均 recall 动 0.08~0.5**，
导致任何改动的效果都无法判断（我们已经因此误判过两次）。

**目标：把评测样本从 14 份扩到 100 份以上。**

> ⚠️ 这一步**不改产品**，只补「能不能证明」的能力。别顺手改 `ai/app/` 或 `server/`。

---

## 二、要做到什么（验收标准）

| # | 验收项 | 怎么验 |
|---|---|---|
| 1 | 判决语料 ≥ **100 份**，五段齐全 | 每份都有 claim / defense / found / reasoning / judgment，空值为 0 |
| 2 | 案由限定**相邻关系纠纷** | 抽查 10 份，案由一致 |
| 3 | 新语料**不进公开仓库** | `git status` 看不到新抓的判决正文 |
| 4 | 有清单：案号 + 来源 URL + sha256 | 别人能照着清单自己重抓 |
| 5 | `scripts/eval_statutes.py` 能跑通，并输出新数字 | 脚本要能在**没有这份语料时优雅报错**，不能崩 |
| 6 | 现有测试全过 | Python 97 条 + 前端 11 条 |
| 7 | 文档更新 | 写清样本量、抓取日期、口径没变 |

---

## 三、怎么做

### 1. 抓取

现有可用的抓取脚本在 `scripts/probe/` 下（`sh_court_fetch.py`、`probe_hshfy.py` 等），
主源是**上海法院网**，实测：
- 免登录、无 WAF、全文公开
- **3–5 秒/请求**，需要限速，别把人家站点打挂
- 有 1,890 条相邻关系纠纷判决可扩

> 抓 100 份 ≈ 10–15 分钟。**必须限速**，并遵守站点 robots。

### 2. 解析

输出格式**必须和现有 `corpus/parsed/judgments.jsonl` 完全一致**：

```json
{"case_no": "（2025）沪0101民初6309号", "court": "…", "file": "…",
 "claim": "…", "defense": "…", "found": "…", "reasoning": "…", "judgment": "…"}
```

⚠️ **五段缺一不可**。缺段落的直接丢弃，不要用空串凑数——
标答是从 `reasoning` + `judgment` 里抠条号的，缺了这两段这条就废了。

### 3. 放哪里

| 内容 | 位置 | 进仓库吗 |
|---|---|---|
| 前 14 份（现有） | `corpus/parsed/judgments.jsonl` | ✅ 进（保持现状，别动） |
| **新抓的 86+ 份** | `corpus/eval/judgments_bulk.jsonl` | ❌ **不进** |
| 清单（案号/URL/sha256） | `corpus/eval/manifest.jsonl` | ✅ 进 |
| 原始文件 | `corpus/eval/raw/` | ❌ 不进 |

**理由**：判决书是公开文书，但**由这个仓库再分发 100 份，性质就变了**。
仓库里留 14 份是为了让别人能跑起来，评测用的放大样本留在本地，附清单让别人自己抓。

改 `.gitignore` 加：
```
corpus/eval/judgments_bulk.jsonl
corpus/eval/raw/
```

### 4. 评测脚本

`scripts/eval_statutes.py` 现在只读 `corpus/parsed/judgments.jsonl`。要改成：

- 默认读**能读到的全部**（现有 14 份 + `corpus/eval/` 里的）
- `corpus/eval/` 不存在时**不能崩**，提示"只跑了 14 份，样本偏小"
- **指标口径一个字都别改**：recall@5 / recall@10 / 除第 288 条外 recall@5

> 口径一改，新旧数字就没法比了。这是这个任务唯一的"绝对不能动"。

---

## 四、硬约束（红线）

1. **不动产品代码**：`ai/app/`、`server/`、`web/` 一律不改。
2. **不动现有 14 份语料**，它们已经在仓库里、被文档引用。
3. **不换指标口径**，见上。
4. **不破坏测试**：`ai/tests/*` 分批跑，全部必须通过。
5. **不引入新依赖**，除非确实必要（现在只用了 requests / fastapi / numpy）。
6. **提交信息写「为什么」**，不是「update」。参考现有提交。

---

## 五、交付什么

- [ ] `corpus/eval/judgments_bulk.jsonl`（本地，不进库）
- [ ] `corpus/eval/manifest.jsonl`（进库，含案号/URL/sha256/抓取日期）
- [ ] `scripts/fetch_eval_corpus.py`（抓取 + 解析 + 校验，可复现）
- [ ] `scripts/eval_statutes.py` 改成多来源读取
- [ ] `docs/回测结果.md` 补一节：新样本量下的数字
- [ ] 一次 commit，说明改了什么、为什么

---

## 六、做完怎么验

```bash
# 1) 语料完整性
python -c "import json;rows=[json.loads(l) for l in open('corpus/eval/judgments_bulk.jsonl',encoding='utf-8')];print(len(rows), sum(1 for r in rows if all(r.get(k) for k in ('claim','defense','found','reasoning','judgment'))))"

# 2) 评测能跑
python scripts/eval_statutes.py

# 3) 测试没坏
for t in ai/tests/test_rag.py ai/tests/test_assistant.py ai/tests/test_coupling.py ai/tests/test_validate.py ai/tests/test_store.py; do python $t; done

# 4) 新语料没进库
git status --short | grep -c "corpus/eval/judgments_bulk" # 应为 0
```

---

## 七、如果抓取失败

上海法院网如果临时不可用，**不要去找替代源凑数**——换个源的案由口径可能不一样，
标答就不可比了。直接回来说"抓取失败 + 原因"，比抓一堆不一致的数据强。
