# 遗留治理三条（A 旧原型清理 / B 同步写并发 / C 乐观锁）评估结论（2026-11-26）

> 输入：一份「A 旧原型后端清理 / B 同步写并发 / C 乐观锁 + recover 入锁」的提案。
> 本文是对这份提案的**核实结论 + 推荐取舍**，不是重抄。
>
> **一句话结论：按「会不会产生错误结果」排序，不按「代码是不是冗余」排序。**
>
> | | 推荐 | 理由 | 真实工时 |
> |---|---|---|---|
> | **A 旧原型清理** | ✅ 做，分两步；脚本移到 `archive/` **不删** | `simulate.py` 与 `graph.py` 并存是「改了不生效」陷阱 | 1h + 3h |
> | **B 同步写并发** | ✅ **强烈推荐，优先做** | 唯一会真的**丢用户数据**的漏洞，修复成本最低 | 2.5h |
> | **C 乐观锁** | ⚠️ 只做「加 `@Version` + 映射 409」 | 单实例下收益很小，多实例锁是空谈 | 1h |

---

## 零、核实结果一览

对提案里的每一条都对着代码验过，结论如下。

| 提案说法 | 核实 | 备注 |
|---|---|---|
| `store.py` 是第二份 SQLite | ✅ 属实 | 与「Java 唯一写者」直接冲突 |
| `simulate.py` 525 行 | ⚠️ 实际 **420 行** | 量级对，不影响结论 |
| `server.py:72` / `:94` 有 `store.init()` + `_seed()` | ⚠️ 行号不准，结构属实 | 竞态风险真实存在 |
| `server.py` 989 行，新旧接口混在一起 | ✅ 属实 | 删接口时需先划清单 |
| `step()` / `resume()` 无锁、无 `turn_index` 复核 | ✅ **完全属实** | 见 §二 实测代码 |
| `commitJob():419` 有 `jobLocks` + `turns.size() == turn_index` | ✅ 属实 | 这是正确的范式，直接复用 |
| `get():146` 每次都调 `recover()` | ✅ 属实 | 提案漏了「recover 阻塞 GET」的问题 |
| `NegotiationEntity` 没有 `@Version` | ✅ 属实 | 单实例下影响有限 |

**总体：三条提案都成立，没有误报。**
但**推荐结论各不相同** —— 下面逐条给。

---

## 一、A. 旧原型后端清理

### 1.1 推荐：✅ 做，但**分两步**，脚本**移走不删**

### 1.2 提案漏掉的一个更重要的问题

提案把 A 定性为「1000+ 行死代码，最大遗留」。**这个定性偏低。**

真正的问题不是「冗余」：

> **`ai/app/simulate.py`（420 行，旧预演器）与 `ai/app/graph.py`（411 行，当前预演器）并存。**
>
> 万一有人改了 `simulate.py` 以为在改产品行为，**实际上完全没生效**。

**这不是「代码冗余」，这是「改了不生效」的陷阱。** 比 1000 行死代码严重得多 ——
死代码不会骗人，**双份逻辑会**。

### 1.3 分两步做

```
第一步（约 1 小时，零风险）
  - 删 web/src/components/TranslateDialog.vue（156 行，无任何 import）
  - 删 api.simulate / getJob / getRun / analyze（无调用方）
  - 删 stepNegotiationStream（无调用方）
  - 删 @element-plus/icons-vue（若确认只被已删组件使用）
  → 立刻验证：前端能跑、测试全绿

第二步（约 3 小时，有风险）
  - 删 Python /api/*、/internal/simulate、/internal/analyze
  - 删 store.py / simulate.py / translate.py
  - 启动只保留预热，不再 _seed
  - 删 Java SimulationController / SimulationService / AnalyzeController / RunEntity / RunRepo
  - CaseService 的 runs 字段一起摘掉
  → 旧 /api 一删，种子竞态自然消失
```

**为什么分两步**：第一步能立刻验证「前端还能跑、测试还是绿的」，**给你信心**。
第二步才是大手术 —— 一起做的话，一旦出问题你分不清是哪部分引起的。

### 1.4 关于旧脚本：**移到 `scripts/archive/`，不要删**

| 脚本 | 依赖 | 处理 |
|---|---|---|
| `ai/tests/test_store.py` | store.py | **删除**（测试随实现死） |
| `run_simulation.py` | simulate | 移到 `archive/` |
| `run_cases.py` | simulate | 移到 `archive/` |
| `run_translate.py` | translate | 移到 `archive/` |
| `stability_test.py` | simulate | 移到 `archive/` |
| `scripts/backtest/run.py` | simulate | 移到 `archive/` |
| `scripts/show_one_case.py` | simulate | 移到 `archive/` |

**理由是答辩风险，不是代码洁癖：**

> **材料里引用过的脚本，删了之后评委问「这个数字怎么来的」，你拿不出来。**

移到 `archive/` + 在 README 写一行「不再维护，仅作历史记录」，比删掉安全。

### 1.5 `_seed` 竞态

提案说「旧 /api 一删，种子竞态自然消失」—— **这个推理是对的**，因为 `_seed` 只服务旧 store。

但如果第二步暂时不做，**最小方案也值得做**：

```
INSERT OR IGNORE + 只在一个进程 seed  → 约 30 分钟
```

**因为它是唯一的真 bug**：`--workers 2` 时 IntegrityError 会导致其中一个 worker 起不来。

### 1.6 删之前必须做的一步（提案没提）

`ai/server.py` 989 行，**新接口 `/internal/jobs/*` 和旧接口 `/api/*` 混在一起**。

```bash
grep -n "@app\.(get|post|put|delete)" ai/server.py
```

把结果**分成「新 / 旧」两组，对着清单删，别对着行号删**。

> **这 10 分钟能省掉后面的返工。**
> 最容易出的事故是：删 `/api/*` 时误删一个新接口的分支，
> **测试还是绿的，但某个功能静默失效。**

---

## 二、B. 同步写并发

### 2.1 推荐：✅ **强烈推荐，三条里优先级最高**

### 2.2 实测代码确认（[NegotiationService.java](file:///d:/agent-project/jieling-shapan/server/src/main/java/com/jieling/service/NegotiationService.java)）

`step()`：

```java
// :683
public Map<String, Object> step(String negId) throws Exception {
    NegotiationEntity e = loadForStep(negId);      // ← 锁外读
    JsonNode resp = python.negotiateStep(state);   // ← 10–20 秒模型调用
    ArrayNode arr = (ArrayNode) caseService.parse(e.getTurnsJson());
    arr.add(turn);                                 // ← 直接 add，没复核 turn_index
    repo.save(e);
```

`resume()`：

```java
// :805
NegotiationEntity e = repo.findById(negId).orElseThrow(...);  // ← 锁外读
JsonNode resp = python.negotiateResume(payload);              // ← 模型调用
ArrayNode arr = (ArrayNode) caseService.parse(e.getTurnsJson());
arr.add(turn);                                                // ← 没复核
e.setPendingJson(null);                                       // ← 直接清
repo.save(e);
```

**确认：`step()` 和 `resume()` 都没有 `jobLocks`，也没有 `turn_index` 复核。**

而 `commitJob():419` 是对的：

```java
synchronized (jobLocks.computeIfAbsent(negId, k -> new Object())) {
```

### 2.3 为什么这是三条里最值得做的

**它是唯一会真的丢用户数据的漏洞，而且修复成本最低（2–3 小时）。**

具体丢写时序：

```
t=0    tab A: GET 读到 turns.size()=4
t=0    tab B: GET 读到 turns.size()=4
t=0    A: 调 Python（15 秒）
t=0    B: 调 Python（15 秒）        ← 两次模型调用，都烧钱
t=15   A: add(turn_A) → save 成 5 句
t=16   B: add(turn_B) → save 成 5 句 ← 覆盖 A，turn_A 消失
```

**结果三重损失：丢一句 + 烧两次调用 + 用户看到对话「跳了一段」。**

前端 busy 早退只降低误触，**挡不住两个标签页** —— 这正是进度广播里「另一标签页在跑」那条提示想覆盖的场景。

### 2.4 改法（基本采纳提案，补一处）

```
1. step() / resume() 与 commitJob 共用 jobLocks.computeIfAbsent(negId)
2. 进锁后重新 repo.findById
3. 调 Python 前记下 expected_turns = turns.size()（resume 再记 pending_token）
4. 返回后在锁内复核：
     turn 数变了        → 丢弃结果，返回 409「这一轮期间有别的写入，请刷新再试」
     resume token 对不上 → 400
5. fork 只是新建两支、不改源预演 → 可以不加锁
6. 前端不用改结构，ForkCompare 的 busy 已有，补一句 409 文案即可
```

### 2.5 提案漏掉的一处（重要）

提案说「锁内会包住 10–20 秒的模型调用，只影响同一场预演，单人演示无感」——
**这个判断是对的**。但要注意 `get():146` 每次都调 `recover()`：

```java
// get():146
recover(e);
```

**如果 `recover()` 也进同一把锁，用户每刷新一次页面都要等锁。**

**改法：`recover()` 的锁用 tryLock 语义 —— 抢不到就跳过（下次刷新再补），不能阻塞 GET。**
`recover` 本来就是「自愈」，晚一点没影响。

### 2.6 不做的方案

提案备选「把分叉和 resume 也改成 job 接口（天然带 turn_index）」——
**一致性最好，但要加 `/internal/jobs/resume` + Java job 分支 + ForkCompare 轮询，成本约翻倍。**

**赛前不值得。** 用「锁 + 复核」即可。

### 2.7 工时与测试

```
step() / resume() 进 jobLocks + 复核 turn_index   → 约 2 小时
recover() 改用 tryLock                            → 约 30 分钟
```

测试：假 Python 延迟 + 两个线程，断言「一个成功、一个 409」。

---

## 三、C. 乐观锁 + recover 入锁

### 3.1 推荐：⚠️ **只做「加 `@Version` + 映射 409」**

### 3.2 为什么收益小

提案自己也写了「现在单实例部署」。那么在单实例下：

- `jobLocks` 已经把同 `negId` 的写串行化了（**B 做完之后**）
- `@Version` 真正解决的是**多实例**下的静默覆盖
- **而你现在没有多实例** —— RDS / DCS 还没上

> **做了 `@Version` 之后，单实例下唯一的变化是：bug 从「静默覆盖」变成「抛异常」。**
> **但 B 做完后，单实例下已经没有覆盖了。**

`@Version` 在这里是**保险**，不是必需。

### 3.3 真实工时比提案更少

| 项 | 推荐 | 理由 | 工时 |
|---|---|---|---|
| `NegotiationEntity` 加 `@Version` | **可以做** | 1 行，换 RDS 后立刻有用 | 5 分钟 |
| `ObjectOptimisticLockingFailureException` → 409 | **必须配套做** | 有异常不处理就是 500 | 20 分钟 |
| `commitJob` / `recover` 重读重试一次 | **做** | 同上 | 40 分钟 |
| 多实例 DB 行锁 / Redis 锁 | ❌ **不做** | 单实例，做了也用不上 | — |
| 并发造冲突的单元测试 | ❌ **不做** | 单实例难造，造出来也不真实 | — |

**合计约 1 小时，比提案的 1–2 小时更少** —— 因为**不需要写测试**。

> **单实例下这个异常很难造，硬造的测试也没有多实例真实性。
> 写成「已知限制」里的注释更划算。**

### 3.4 DDL 说明

本地 H2 是 `ddl-auto: update`，加字段自动加列；以后换 PostgreSQL 也一样。
**这一条提案是对的，不需要额外迁移脚本。**

---

## 四、执行顺序建议

### 4.1 如果只有半天

```
1. B（step/resume 的锁 + 复核）     ← 会丢数据，最急
2. A 第一步（删前端死代码）          ← 零风险，立刻见效
3. A 第二步的半段（删 simulate.py）  ← 消除「改了不生效」的陷阱
```

**`store.py` / `/api/*` / Java 旧链路可以放到第二天** ——
它们不影响正确性，只影响叙事干净度。

### 4.2 完整顺序

| 顺序 | 项 | 工时 | 为什么排这里 |
|---|---|---|---|
| 1 | B：step/resume 入锁 + 复核 | 2h | 唯一丢数据 |
| 2 | B：recover 改 tryLock | 0.5h | 依赖同一把锁 |
| 3 | A 第一步：前端死代码 | 1h | 零风险，先建立信心 |
| 4 | A 第二步：接口清单 → 删 Python 旧后端 | 2h | 消除双逻辑陷阱 |
| 5 | A 第二步：删 Java 旧链路 | 1h | 同上 |
| 6 | C：`@Version` + 409 映射 + 重读重试 | 1h | 保险，换 RDS 前补 |
| 7 | A：脚本移 `archive/` + README 说明 | 0.5h | 答辩材料安全 |

**总计约 8 小时**，可分两天。

---

## 五、判断标准（比工时更重要）

> **B 会丢用户数据。**
> **A 会造成「改了不生效」的误解。**
> **C 只是叙事干净。**

**排优先级时按「会不会产生错误结果」排，不按「代码是不是冗余」排。**

这也解释了为什么提案把 A 排第一（1000+ 行，量最大），
**但我把 B 排第一** —— 因为删 1000 行不改任何行为，漏一句却会让对话少一段。

---

## 六、一句话总结

| 结论 | 内容 |
|---|---|
| **A** | 推荐做，**分两步**；脚本**移到 `archive/` 不要删**；删之前**先列接口清单** |
| **B** | **强烈推荐，优先做**；`step`/`resume` 进 `jobLocks` + 复核 `turn_index`；`recover` 用 **tryLock** 不阻塞 GET |
| **C** | 只做 **`@Version` + 409 映射 + 重读重试**（1h），**不做**多实例锁与并发测试 |

**三条提案都没有误报，唯一要改的是优先级与取舍。**

---

## 七、落地记录（2026-12-01）

按 §4.2 的顺序执行，全部完成。

### B 同步写并发

- `jobLocks` 的值从 `Object` 改成 `ReentrantLock`；`step` / `resume` /
  `finish` / `updatePersona` / `commitJob` / `storeSensitivity` /
  `storePending` / `startSensitivity` 共用
- 锁内重读，记下调用前的 `turns.size()` 和 pending token；返回后复核：
  - turn 数变了 → `Conflict`（409）
  - resume 的 token 对不上 → 「这张越界卡片已经处理过了」（409）
  - finish 还复核「还没有推荐方案」；updatePersona 虽快也入锁，
    避免模型跑一半改人设
- `recover` 用 `tryLock`，抢不到直接跳过，GET 不阻塞
- 新增 `web/Conflict.java` + `ApiExceptionHandler` 映射 409
- 测试：`NegotiationConcurrencyTest` —— 在 mock 的 `negotiateStep` 里
  模拟另一个实例先提交，断言 409 且先提交的那句还在

### A 旧原型清理

- 第一步：删 `TranslateDialog.vue`、`api.simulate/getJob/getRun/analyze`、
  `stepNegotiationStream`、`@element-plus/icons-vue`
- 第二步：
  - Python 删 `/api/*`、`/internal/simulate`、`/internal/analyze`、
    `store.py` / `simulate.py` / `translate.py`；启动不再 `_seed`
  - Java 删 `SimulationController` / `SimulationService` / `AnalyzeController` /
    `RunEntity` / `RunRepo`；`run_count` 改为多轮预演场次
  - 旧脚本移到 `scripts/archive/`（不删），附 README 说明
- 删前按 §1.6 列过接口清单，没误删 `/internal/*`

### C 乐观锁

- `NegotiationEntity` 加 `@Version`（`BIGINT DEFAULT 0`，已有库自动加列）
- `commitJob` / `recover` 冲突时重读重试一次；`recover` 再失败就放弃
- `OptimisticLockingFailureException` → 409
- 实测发现并修了一个真 bug：`startSensitivity` 调完 `jobStatus` 后
  还用旧实体 save，会覆盖刚落库的扫描结果；现在先重读再清登记

### 测试

Python **165**（删掉 `test_store` 5 项 + simulate 相关 6 项）· Java **24** ·
前端 **27**。服务已重启，旧库自动迁移成功。

### 未做（按本文取舍）

- 多实例 DB 行锁 / Redis 锁（当前单实例）
- 并发冲突单元测试之外的「多实例真实性」测试
- 过度防护三处、Redis 令牌桶首次连接、ForkCompare 组件测试
  （见 `docs/代码复查-2026-11-30-整体扫描.md` §五）