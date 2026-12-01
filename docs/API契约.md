# API 契约

> **这份文档是前端和后端之间唯一的约定。**
>
> 现在的实现是 Python（FastAPI）。以后换成 Java 时，**只要按这份契约实现，
> 前端一行都不用改**。
>
> ⚠️ 硬规矩：
> 1. **字段一律 snake_case**（上个项目被 camelCase/snake_case 咬过三次）
> 2. **不许改已有字段的名字和类型**，只能新增
> 3. 枚举值一律中文，不用英文缩写 —— 前端直接显示，不用维护映射表
> 4. 时间一律 ISO 8601 带时区：`2026-10-22T18:30:00+08:00`

---

## 通用约定

### 错误格式

所有非 2xx 响应：

```json
{
  "error": {
    "code": "case_not_found",
    "message": "给调解员看的中文说明"
  }
}
```

### 枚举

| 枚举 | 取值 |
|---|---|
| 预演结论 | `能成` / `改一改能成` / `谈不成` |
| 条款反应 | `接受` / `有条件接受` / `拒绝` |
| 打回点严重度 | `deal_breaker` / `negotiable` / `minor` |
| 作业状态 | `running` / `done` / `failed` |

---

## 一、案子

> 三层：**案子 → 方案版本 → 预演记录**。
> 预演记录里存的是**条款快照**，所以以后改了方案，历史记录也不会被污染。

### `GET /api/cases`

```json
{
  "cases": [
    {
      "case_id": "c_9f3a1b2c",
      "title": "练琴噪音",
      "summary": "赵某家孩子每晚练琴到十一点…",
      "parties": [{"role": "甲方", "name": "孙某", "position": "…", "bottom_line": "…"}],
      "run_count": 3,
      "created_at": "2026-10-24T10:00:00+08:00",
      "updated_at": "2026-10-24T11:20:00+08:00"
    }
  ]
}
```

### `POST /api/cases`

```json
{
  "title": "练琴噪音",
  "summary": "…",
  "parties": [
    {"role": "甲方", "name": "孙某", "position": "公开立场", "bottom_line": "私密底线",
     "life_situation": ["倒班/夜班", "独居"], "notes": "性格、顾虑"}
  ]
}
```

响应 `201`：`{"case_id": "c_9f3a1b2c"}`

> `bottom_line` 是调解员自己填的推断，**只在本系统内使用，不发给对方 agent**。
>
> `life_situation` 是可选的生活状况标签（夜班、老人同住、孩子备考…）。
> 它会**并进人设的 notes 一起喂给模型** —— 这些直接影响当事人能让到哪一步。

### `GET /api/cases/{case_id}`

```json
{
  "case_id": "c_9f3a1b2c",
  "title": "练琴噪音",
  "summary": "…",
  "parties": [{"role": "甲方", "name": "孙某", "position": "…", "bottom_line": "…", "notes": "…"}],
  "plans": [
    {"plan_id": "p_a1b2", "version": 1, "clauses": [{"clause_id": "1", "text": "…"}],
     "note": "初稿", "created_at": "…"}
  ],
  "runs": [
    {"run_id": "r_x1", "plan_id": "p_a1b2", "status": "done",
     "overall": "谈不成", "rejection_count": 2, "created_at": "…"}
  ],
  "created_at": "…", "updated_at": "…"
}
```

### `PATCH /api/cases/{case_id}`

只传要改的字段：`{"title": "...", "summary": "...", "parties": [...]}`

### `DELETE /api/cases/{case_id}`

连同它的方案版本和预演记录一起删。响应 `204`。

---

## 一·五、方案版本

### `POST /api/cases/{case_id}/plans`

```json
{"clauses": [{"clause_id": "1", "text": "…"}], "note": "改了点3，缩短了期限"}
```

响应 `201`：`{"plan_id": "p_a1b2", "version": 2, "clauses": [...], "note": "…"}`

> `version` 由后端自增，前端不要自己算。

### `GET /api/plans/{plan_id}`

```json
{"plan_id": "p_a1b2", "case_id": "c_9f3a1b2c", "version": 2,
 "clauses": [...], "note": "…", "created_at": "…"}
```

---

## 一·六、多轮对抗预演 ⭐ 产品主流程

> **一轮一个请求**，不是一个请求跑完整场。
> 因为调解员要在轮次之间改人设 —— 那是产品的一部分，不是可选项。

### `POST /api/negotiations`

```json
{
  "case_id": "c_1",
  "plan_id": "p_3",
  "plan": [{"clause_id": "1", "text": "九点前结束练琴"}],
  "max_rounds": 6
}
```

> `plan_id` 可选：来自已存版本就传，手写的就不传（或传 `null`）。
> 传了也只是「声称」—— 服务端会拿 `plan` 的内容跟那一版存的对一遍。
> **`plan` 始终是本场预演真正要谈的东西**，`plan_id` 只决定显示哪个版本号。

响应 `201`：完整状态

```json
{
  "neg_id": "n_abc123",
  "case_id": "c_1",
  "status": "running",
  "max_rounds": 6,
  "round_no": 0,
  "party_count": 2,
  "plan_id": "p_3",
  "plan_label": "v3",
  "plan": [{"clause_id": "1", "text": "九点前结束练琴"}],
  "personas": {
    "甲方": {"name": "孙某", "role": "甲方", "position": "…", "bottom_line": "…",
             "life_situation": [], "notes": ""},
    "乙方": {"name": "赵某", "role": "乙方", "position": "…", "bottom_line": "…",
             "life_situation": [], "notes": ""}
  },
  "turns": []
}
```

> `personas` 从案子的当事人初始化。`bottom_line` 是调解员填的推断，**只在系统内使用**。

#### `plan_label`：本场预演到底在谈哪一版

| 传入的 `plan_id` | 条款内容和那版一致？ | `plan_id` | `plan_label` |
|---|---|---|---|
| 无 | — | 不返回 | `草稿（未存版本）` |
| `p_3` | 是 | `p_3` | `v3` |
| `p_3` | 否（改了没存版本） | `p_3` | `v3（含未保存修改）` |
| `p_x` | 版本不存在 | `p_x` | `未知版本（原方案已删除）` |

**这个判断只能在后端做。** 前端算的话，换个客户端就对不上了。
`plan_label` 落库，`GET`／列表接口都要返回 —— 界面上「本次预演基于 v3」靠它。

> **`GET /api/negotiations/{neg_id}`** 返回同样的完整状态。如果上一次 step / finish
> 已经算完、但 Java 还没来得及落库（Java 重启过），GET 会先从 Redis 的 outbox
> 把结果补进来再返回 —— **幂等，不会重复**（靠 `turn_index` 判断）。

### `POST /api/negotiations/{neg_id}/step`

**一个人说一句**。响应是完整状态，`turns` 多一条。

> ⚠️ **一轮 = 双方各说一句，一次 step 只产出一句。**
> 所以 `turns` 里存的是**句**，不是轮：`round_no` 会把同一轮的两句标成同一个数字。
> 完整状态里还有 `party_count`（几个人），前端用它算「这一轮还差几句」。
>
> 为什么不在一个请求里跑完一轮：两个人一起憋十几秒，界面上什么都没发生。
> 现在第一个人说完就能显示出来。

每个 `turn` 有两层：

```json
{
  "round_no": 3,
  "speaker": "甲方",
  "speech": "你说了这么多还是不肯道歉？那两千块我可以不要，但道歉不能免。",

  "position": "坚持必须道歉，赔偿可以放弃",
  "acceptable_if": "对方当面道歉",
  "conceded": "明确表示可以放弃两千元赔偿",
  "probing": "试探对方是否愿意在调解员面前正式道歉",

  "concession_source": "换来的",
  "concession_trigger": "你出两千，我就不拆了",
  "concession_risk": ""
}
```

**`speech` 是对方能听到的；后几项只有分析层能看到。**
立场随轮次移动的过程，就是底线被试探出来的过程。

> ⚠️ `concession_source` / `concession_trigger` / `concession_risk` 是**代码判定**的，
> 不是模型自报的。Java 原样存进 `turnsJson`，下一轮和 finalize 都要传回去 ——
> 漏传的话，分析师看到的每一轮都会变成「没让」。

### `POST /api/negotiations/{neg_id}/step-stream` ⚡ 流式

和 `/step` **结果完全一样**，只是边生成边推。SSE（`text/event-stream`）。

```
data:{"type":"delta","speech":"孙先生，这事儿"}
data:{"type":"delta","speech":"孙先生，这事儿必须先说清楚。"}
data:{"type":"turn","neg_id":"n_xxx","turns":[…],…,"warnings":[]}
```

| 事件 | 含义 |
|---|---|
| `delta` | **到目前为止的整句话**（不是增量片段）。前端按整句替换气泡文字，丢一行也不会错位 |
| `turn` | 最终结果，结构**同 `/step` 的返回** |
| `error` | 这一轮失败 |

**约定：**

- ⚠️ `delta` 里的字是**模型正在写什么**，没经过格式校验、让步核对、底线冲突判定。
  **只配出现在「正在说」的气泡里，不能拿去算任何东西。**
  真正的结果只有 `turn`。
- ⚠️ **Java 仍是唯一写者**：`turn` 到了才落库，中途断掉什么也不留。
- 用 POST 而不是 GET，所以前端要用 `fetch` + `ReadableStream` 读，
  **不能用 `EventSource`**（它只发 GET）。
- 流式只在**首字之前**重试。已经吐字了再重试，用户会看到同一句话说两遍。

### `POST /api/negotiations/{neg_id}/resume` 🛑

**处理一句被「越界让步」拦下来的发言（P2）。**

当一场预演里某人让出了他底线里写明绝不让的东西，`/step` 不会把这一句落库，
而是在状态里返回一个 `pending`：

```json
{
  "pending": {
    "resume_token": "一次性令牌",
    "reason": "越界让步",
    "topic": "道歉",
    "speaker": "乙方",
    "conceded": "愿意当着调解员面口头认错",
    "turn": {"round_no": 4, "speaker": "乙方", "speech": "…", "...": "…"}
  }
}
```

> ⚠️ `pending.turn` **不在 `turns` 里** —— 调解员还没接受，它就不算这场对话的一部分。
> 有 pending 时 `/step` 和 `/finish` 都会被拒（400），必须先 resume。
> 刷新页面 `GET` 也会带回 `pending`，卡片不会丢。

```json
{"decision": "accept"}
```

| decision | 结果 |
|---|---|
| `accept` | 这一句落进 `turns`；**推荐方案里永久带一条「要先确认：这条结论需要当面核实」** |
| `retry` | 这一句作废，同一方带着「不许再让 X」的加重约束重说一次；如果又越界，会返回新的 `pending` |

响应是完整状态。`accept` 之后 `pending` 消失、`turns` 多一条；`retry` 之后
`pending` 可能换成新的一句，也可能消失（重跑出来守住了底线）。

> 开关在后端：**默认开**；设 `JIELING_INTERRUPT_ON_RISK=0` 就退回
> 原来「只标记不拦」的行为（`turn.concession_risk` + `warnings`）。

### `GET /api/negotiations/{neg_id}/progress` 📡 进度广播（P4）

这一步现在跑到哪了。**只读 Redis，不调模型**，前端每 1.5 秒轮询一次。

```json
{
  "active": true,
  "status": "running",
  "speaker": "甲方",
  "round": "1",
  "speech": "调解员，我先说一句。修是肯定要修的…",
  "updated_at": "1795599999.123"
}
```

| 字段 | 含义 |
|---|---|
| `active` | 还有一步在跑（或停在越界让步上等人决定） |
| `status` | `running` / `interrupted` / `done` / `error` |
| `speech` | 到目前为止的整句话（流式时约 0.4 秒更新一次） |
| `stage` | `analyst` = 正在出推荐方案 |

没有记录时返回 `{"active": false}`。**它只用于显示**：真正落库永远走 step / finish；
刷新页面也还在，因为记录在 Redis 里（TTL 10 分钟）。

> 典型用法：A 标签页在跑，B 标签页打开同一场，能看到「甲方 正在说…」；
> 跑完 B 自动刷新。停在越界让步上时，B 会把 pending 卡片拉下来。

---

### `POST /api/negotiations/{neg_id}/jobs/step` ⚙ 任务队列（P4 完整版）

把「跑一句」丢进 Redis Stream，**立刻返回 job_id**。真正的执行在独立 worker 里，
所以 Java 中途重启也不影响这一步跑完。

```json
{"job_id": "j_abc123"}
```

- 有 pending / 已结束 / 到轮数上限 → 400（和 `/step` 一样的前置检查）
- Redis 队列不可用 → 503

`POST /api/negotiations/{neg_id}/jobs/finish` 同理，丢「出推荐方案」。

### `GET /api/negotiation-jobs/{job_id}`

```json
{
  "job_id": "j_abc123",
  "status": "running",
  "progress": {"speaker": "甲方", "round": "1", "speech": "…"}
}
```

| status | 含义 |
|---|---|
| `queued` / `running` | 还在跑；轮询 `progress` 画「正在说」 |
| `done` | 结果已落库，返回里带 `negotiation`（完整状态） |
| `interrupted` | 越界让步，返回里带 `negotiation`（含 pending 卡片） |
| `error` | `message` 是原因 |

> ⚠️ 路径是 `/api/negotiation-jobs/{id}`，**不是** `/api/jobs/{id}` ——
> 后者是旧版异步预演的。
> `done` 时这个 GET 会**顺手落库**（幂等），前端拿到 `negotiation` 直接替换即可。
> 没有 worker 在跑时，任务会一直 `queued`；前端 2 分钟后提示。
> `kind` 是 `step` / `finalize` / `sensitivity`：前两种的结果是对话 / 推荐方案，
> 扫描的结果在 `result`（同时落进 `negotiation.sensitivity`），**不碰**对话。

---

### `PATCH /api/negotiations/{neg_id}/personas`

调解员中途改人设。只传要改的字段：

```json
{"role": "乙方", "bottom_line": "其实可以接受书面致歉，但绝不当面说对不起"}
```

响应是完整状态。**下一轮立刻生效；已经说过的话不变 —— 那是历史。**

### `POST /api/negotiations/{neg_id}/finish`

对话结束，出推荐方案。

```json
{
  "recommendation": {
    "plan": [
      {"clause_id": "1", "text": "九点前结束练琴"},
      {"clause_id": "2", "text": "手写道歉信，表明歉意但不承认练琴本身有错"}
    ],
    "why": "乙方第4轮拒绝当面道歉，甲方第3轮坚持…因此引入书面道歉作为替代",
    "zopa": [
      {"issue": "道歉形式", "a_needs": "当面诚恳道歉", "b_offers": "绝不道歉",
       "overlap": "没有", "note": ""}
    ],
    "unresolved": ["道歉的字面定义"],
    "next_move": "分头沟通：问甲方能否接受书面形式"
  }
}
```

> `zopa[].overlap` 只能是 `有` / `没有` / `需要新变量`。
> 说"没有"是允许的，也是常对的 —— 不要硬凑一个方案。

### `POST /api/negotiations/{neg_id}/forks` 🧪 分叉实验（P5）

从**同一条对话历史**分两支：前 `at_turn` 句逐字复制，之后只改一个人设。

```json
{
  "at_turn": 4,
  "max_rounds": 4,
  "variants": [
    {"label": "乙方：最多再出三千", "role": "乙方", "bottom_line": "鉴定费最多再出三千"},
    {"label": "乙方：最多再出八千", "role": "乙方", "bottom_line": "鉴定费最多再出八千"}
  ]
}
```

- `at_turn` 是**句**不是轮：前端用 `roundsDone * party_count` 换算
- 必须恰好 2 支；`role` 必须在该场的人设里
- 返回 `{source_neg_id, forks: [两支的完整状态]}`

两支是**普通的预演记录**：后续 `step` / `finish` / `resume` 全走已有接口。
它们比普通预演多三个字段：

```json
{
  "parent_neg_id": "n_8f49",
  "fork_at": 4,
  "branch_label": "乙方：最多再出三千"
}
```

`GET /api/negotiations/{neg_id}/forks` 返回 `{forks: [...]}`（这场分出来的两支）。

> ⚠️ 分叉**不是**两次独立跑：比较的是「同一个过去下的两个未来」。
> 父场删了不会连带删两支；历史列表里用「分叉 · 标签」标出来。

### `POST /api/negotiations/{neg_id}/sensitivity` 🔬 敏感度扫描（P6）

只改**一个人的底线**，从这场预演的开头重跑前 N 轮（默认 2）+ 出一次推荐方案，
看逐争点的判断在哪条底线上翻。

```json
{
  "party": "乙方",
  "values": [
    "超过16000我宁可去法院判……",
    "超过20000我宁可去法院判……",
    "超过24000我宁可去法院判……",
    "超过30000我宁可去法院判……"
  ],
  "rounds": 2
}
```

- `values` 是**完整的底线文本**（不是单个数字）—— 模型读的是整句话
- 至少 2 条、最多 6 条；重复的会被去重，去重后不足 2 条 → 400
- `party` 必须在该场人设里；有越界让步待决定时 → 400
- 返回 `{job_id, party, values, rounds}`，用 `GET /api/negotiation-jobs/{job_id}` 轮询
- **幂等**：这一场已有扫描在 `queued` / `running` 时，不会再入队一条，
  直接返回 `{job_id: 原来那个, reused: true}` —— 重复点击 / 双标签页不会烧两倍模型调用

`done` 时返回里带 `result`（同时在 `GET /api/negotiations/{neg_id}` 的
`sensitivity` 字段里，刷新还在）：

```json
{
  "kind": "sensitivity",
  "party": "乙方",
  "rounds": 2,
  "temperature": 0.2,
  "values": ["超过16000……", "超过20000……"],
  "runs": [
    {"value": "超过16000……", "ok": true,
     "issues": [{"issue": "赔偿总额", "a_needs": "…", "b_offers": "…", "overlap": "有"}],
     "unresolved": [], "next_move": "…", "plan": [{"clause_id": "1", "text": "…"}]}
  ],
  "issues": [
    {"issue": "赔偿总额", "sequence": ["有", "没有", "有", "有"], "changed": true,
     "kind": "判断翻转", "flip_from": "超过16000……", "flip_at": "超过20000……",
     "from": "有", "to": "没有"}
  ],
  "flips": [ /* = judgment_flips + presence_flips */ ],
  "judgment_flips": [ /* 同样是「有 / 没有 / 需要新变量」之间的变化 */ ],
  "presence_flips": [ /* 争点时有时无（某个 run 里没提），不算判断翻转 */ ],
  "changed": true,
  "complete": true
}
```

> ⚠️ **不写业务表**：扫描不改这一场的对话和推荐方案；结果由 Java 落到
> `sensitivityJson`。扫描期间 worker 被占住，「下一轮」会排队。
> 浏览器刷新后按 `sensitivity_job_id` 接着轮询（done 后这个字段清空）。
> 结论按**方向**读（翻 / 不翻），不按单次数字读 —— 温度压到 0.2 也只是减小随机性。

### `GET /api/cases/{case_id}/negotiations`

这个案子跑过的所有预演，新的在前。**连同结论一起返回**，供「历次对比」用：

```json
{
  "negotiations": [
    {
      "neg_id": "n_e76c", "plan_id": "p_b52d", "plan_label": "v2",
      "status": "done", "round_no": 2, "max_rounds": 3,
      "created_at": "2026-10-26T12:48:00Z",
      "has_recommendation": true,
      "zopa": [{"issue": "鉴定费分担比例", "a_needs": "…", "b_offers": "…", "overlap": "没有", "note": ""}],
      "unresolved": ["鉴定费分担比例无法达成一致"],
      "next_move": "…"
    }
  ]
}
```

> 为什么不一场一场单独拉：一个案子的迭代次数本来就只有几次，
> 一次给全比 N 次请求划算，前端也不用管并发。
> `round_no` 是**轮**（一轮 = 双方各一句），不是句数。

---

## 一·七、方案生成与方案调整

> 闭环的两头：预演**之前**先起草几份，预演**之后**按结果调一版。
> 见 `docs/方案迭代设计.md`。

### `POST /api/cases/{case_id}/plan-options`

```json
{ "count": 3 }
```

响应（**约 30 秒**，一次模型调用，前端必须给等待反馈）：

```json
{
  "options": [
    {"key": "lean_a",  "label": "偏向甲方", "why": "鉴定费 12600 元（70%）、15 天、日罚 200",
     "clauses": [{"clause_id": "1", "text": "…"}]},
    {"key": "balanced","label": "折中",     "why": "各半 9000 元、30 天", "clauses": []},
    {"key": "lean_b",  "label": "偏向乙方", "why": "乙方 5400 元（30%）、45 天", "clauses": []}
  ],
  "warnings": []
}
```

> ⚠️ **结果不落库。** 这是草稿，调解员选中一份填进方案桌，才走「存为版本」。
>
> `warnings` 非空说明这次给的东西可能不可靠，**必须显示出来**。两种常见情况：
> - 两份方案相似度 > 92%（模型偷懒，写成同一份的换词版）
> - 某份的 `why` 里一个数字都没有（说明它只会说空话）

### `POST /api/cases/{case_id}/plan-options-stream` ⚡ 流式起草

同 `/plan-options`，但**写完一份推一份**。SSE。

```
data:{"type":"thinking","chars":106}
data:{"type":"writing","index":0}
data:{"type":"option","index":0,"option":{"key":"lean_a","label":"偏向甲方",…}}
data:{"type":"done","options":[…],"warnings":[]}
```

| 事件 | 含义 |
|---|---|
| `thinking` | 模型的**思维链**在长（只报字数）。约每秒一条 |
| `writing` | 开始写第 `index` 份（还没写完） |
| `option` | 第 `index` 份**写完了**，可以显示了 |
| `done` | 全部完成，结构同 `/plan-options` |

**为什么需要 `thinking`**：实测起草方案时模型**先想 17 秒**才出正文
（思维链和正文是两路 delta）。只流正文等于让用户盯着空屏 17 秒。
现在 0.7 秒就有反馈。

**约定：**

- 三份方案是**一次模型调用**写出来的，不是三次 —— 所以「已完成 1/3」
  只能从流里数（`ai/app/streamjson.py` 的 `JsonArrayExtractor`）。
- 前端**必须按 `index` 先占好三个位置再填**，不能「来一份追加一份」：
  否则第二份先写完时，用户以为它是第一份，等他点的时候位置又变了。
- 只推**写完的**方案。半份拿去给人看，用户会以为条款就是这么写的。
- `thinking` 只报字数、不报内容：思维链里有反复推翻的草稿，
  显示给调解员只会让他以为方案已经定了。

---

### `POST /api/negotiations/{neg_id}/revise`

```json
{ "lean": "toward_a", "note": "可选，调解员的额外要求" }
```

`lean` 只能是 `toward_a` / `balanced` / `toward_b`。
`toward_a` 指的是**人设里第一个**当事人，跟对话里左边那位是同一个人。

响应：

```json
{
  "plan": {"plan_id": "p_4", "version": 4, "note": "偏甲方 · 由「v3」调整",
           "clauses": [{"clause_id": "1", "text": "…"}]},
  "changed": [
    {"clause_id": "3", "kind": "改", "before": "本案诉讼费由双方各自承担。",
     "after": "本案诉讼费由三被告承担。"}
  ],
  "why": "第 3 轮甲方要求至少 12000；内部立场显示他从全额让到 12000…",
  "deltas": [{"target": "诉讼费", "before": "各半", "after": "乙方承担", "favors": "甲方"}],
  "warnings": []
}
```

> **三件必须知道的事：**
>
> 1. **新版本直接落库**，响应里就是存好的版本 —— 没有「保存」这一步。
>    不存的话新方案就成了「草稿（未存版本）」，`plan_label` 的血缘会断。
> 2. **`changed` 是代码 diff 出来的**，不是模型自述的。模型说「我提高了金额」不算数，
>    正文对不上就是没改。
> 3. **方向会被核对。** 模型给每条改动标 `favors`，代码数：
>    往甲方调却让乙方占便宜的更多 → 判调反，**自动重试一次**；
>    还没修好就把 `warnings` 带回来，让调解员自己看。

---

## 二、方案预演（异步，旧版单轮评估）

> ⚠️ **这是旧的一轮评估，产品主流程已经换成上面的一·六。**
> 保留是因为它快（30 秒），适合快速扫一眼；但它不是对抗预演。

预演一次约 **50–60 秒**（3 次模型调用）。**必须异步**，不能做成点了转圈等。

> ⚠️ **2026-12-01 已移除**：`/api/simulate`、`/api/jobs/{id}`、`/api/runs/{id}`
> 和下面的 `/api/analyze` 随旧原型后端（`simulate.py` / `translate.py` /
> `store.py`）一起删除。当前产品用 `/api/negotiations/*`（多轮对抗预演）。

### `POST /api/simulate`

请求：

```json
{
  "case_id": "c_9f3a1b2c",
  "plan_id": "p_a1b2",
  "plan": [
    {"clause_id": "1", "text": "赵某将孩子练琴时间调整为每晚九点前结束。"}
  ]
}
```

> `plan` 是**这次实际要跑的条款**（可能是在某个版本上临时改过还没保存的）。
> `plan_id` 可选，传了就在预演记录里记下来自哪个版本。
> **记录里存的是 `plan` 的快照，不是引用** —— 以后改了方案，旧记录不受影响。

响应 `202 Accepted`：

```json
{"job_id": "j_20261022_1830_7f3a", "run_id": "r_7c1e2d"}
```

> 立刻轮询 `GET /api/jobs/{job_id}` 看进度；跑完之后完整结果也存进了
> `runs` 表，可以用 `GET /api/runs/{run_id}` 随时取回。

### `GET /api/jobs/{job_id}`

**进行中：**

```json
{
  "job_id": "j_…",
  "status": "running",
  "step": "party_b",
  "step_label": "乙方正在逐条反应",
  "progress": 0.66,
  "result": null,
  "error": null
}
```

`step` 取值：`party_a` → `party_b` → `judge` → `done`

**完成：**

```json
{
  "job_id": "j_…",
  "status": "done",
  "step": "done",
  "step_label": "完成",
  "progress": 1.0,
  "result": {
    "party_a": {
      "role_key": "甲方",
      "name": "孙某",
      "overall": "只要对方真的做到前三条，我可以放弃赔偿",
      "bottom_line_hint": "道歉必须有；赔偿可以全免。",
      "reactions": [
        {
          "clause_id": "1",
          "verdict": "接受",
          "reason": "九点前结束能让我晚上休息。",
          "what_would_change": "无条件下可以",
          "evidence": "我上夜班白天要睡觉"
        }
      ]
    },
    "party_b": { "...同上..." },
    "judge": {
      "overall": "谈不成",
      "next_move": "优先修改第3条…",
      "cross_note": "第4条的放弃赔偿以第3条的道歉为前提，第3条不成立第4条也作废",
      "rejection_points": [
        {
          "clause_id": "3",
          "raised_by": "赵某",
          "point": "完全拒绝道歉，没有任何商量余地",
          "severity": "deal_breaker",
          "fix": "改为书面致歉或社区调解声明，避免使用『道歉』字眼"
        }
      ]
    },
    "warnings": [
      "孙某 对每一条都接受。两种可能：① 方案本来就偏向他；② 底线给得太松。请核对。"
    ]
  },
  "error": null
}
```

**失败：**

```json
{
  "job_id": "j_…",
  "status": "failed",
  "step": "judge",
  "step_label": "裁判汇总时失败",
  "progress": 0.66,
  "result": null,
  "error": {"code": "llm_error", "message": "模型调用超时"}
}
```

---

### `GET /api/runs/{run_id}`

取回一次预演的完整记录（含当时的条款快照）。

```json
{
  "run_id": "r_7c1e2d",
  "case_id": "c_9f3a1b2c",
  "plan_id": "p_a1b2",
  "clauses": [{"clause_id": "1", "text": "…"}],
  "status": "done",
  "result": { "party_a": {}, "party_b": {}, "judge": {}, "warnings": [] },
  "error": null,
  "created_at": "2026-10-24T11:20:00+08:00"
}
```

---

## 二·五、查法条 / 类案（同步，毫秒级）

### `POST /api/cases/{case_id}/law-search`

> ⚠️ **不调模型**，纯 BM25。调解员当着当事人的面查，等不了八秒。
> ⚠️ 字段名是**下划线**：后端 `application.yml` 设了
> `property-naming-strategy: SNAKE_CASE`。发驼峰不会报错，
> 会被**静默忽略**（踩过：`topK` / `includeOutcome` 都没生效）。

```json
{"query": "楼上空调外机滴水，墙面渗水", "top_k": 5, "include_outcome": false}
```

```json
{
  "query": "楼上空调外机滴水，墙面渗水",
  "statutes": [
    {
      "law": "中华人民共和国民法典",
      "article_no": 296,
      "article_label": "第二百九十六条",
      "chapter": "第二编 物权 / 第二分编 所有权 / 第七章 相邻关系",
      "text": "不动产权利人因用水、排水、通行、铺设管线等利用相邻不动产的，应当尽量避免对相邻的不动产权利人造成损害。",
      "issue_tags": ["structure", "relocation"],
      "score": 21.48,
      "quote": "不动产权利人因用水、排水、通行、铺设管线等利用相邻不动产的，应当尽量避免对相邻的不动产权利人造成损害。",
      "verified": true
    }
  ],
  "warnings": [],
  "cached": false,
  "cases": [
    {"case_no": "（2025）沪0109民初4475号", "court": "上海市虹口区人民法院",
     "claim": "…", "defense": "…"}
  ]
}
```

**约定：**

| 字段 | 含义 |
|---|---|
| `quote` | **原文切片**。由 `app/rag/cite.py` 逐字校验通过才返回；没过就是空串 |
| `verified` | `false` 表示引文没通过校验，**前端不许显示引文** |
| `cases[].outcome` | 只有 `include_outcome=true` 才出现。**判项是答案，绝不能进模拟当事人的上下文**（项目定义 §5.3） |
| `cached` | P4 起结果缓存到 Redis（TTL 1 小时）。`false` = 这次真查了，`true` = 命中缓存；旧客户端可忽略 |

**限定：**

- 法条库 60 条，只收邻里纠纷真用得上的（总则/物权/相邻关系/物业/隐私/侵权）。
  不是全科法律检索。
- **问得具体才准**。整段案情一把梭的召回数字见 `docs/法条检索.md`，不好看。
- 检索排名高 ≠ 引用成立。任何要展示的引用都必须过 `cite.verify`。

---

## 二·六、助手（流式）

### `POST /api/cases/{case_id}/assistant` ⚡

问助手一句话。SSE。

```json
{"question": "现在谈不下去了，下一步该做什么？"}
```

```
data:{"type":"delta","text":"现在卡在"}
data:{"type":"done","msg_id":"am_xxx","role":"assistant","content":"…",
      "sources":[{"article_no":288,"article_label":"第二百八十八条","text":"…","chapter":"…"}],
      "warnings":[]}
```

**约定：**

- `sources` 是**代码查出来的法条原文**，不是模型复述的。
  界面上凡是显示条文的，一律从这儿取 —— 模型自己说的条号不可信，
  `warnings` 里会点名那些没核对上的。
- 上下文由 **Java 从库里拼**（案情、当事人底线、当前方案、最近一次体检的问题）。
  前端**不用也不能**塞自己的判断进去。
- 助手**不写方案、不预测当事人反应、不判对错**。这三条在
  `ai/app/assistant.py` 里，代码还有两道闸门（条号核对 / 预测性措辞）。
- 详见 [docs/助手.md](助手.md)。

### `GET /api/cases/{case_id}/assistant`

```json
{"messages": [{"msg_id": "...", "role": "user|assistant", "content": "...",
               "sources": [...], "warnings": [...], "created_at": "..."}]}
```

---

## 三、单句分析（同步）

给调解员输入一句话，看争点拆解和翻译。**约 2 次调用，10~15 秒**，同步返回。

> ⚠️ **2026-12-01 已移除**：旧「把敌意翻译成在意」入口和后端一起删了。

### `POST /api/analyze`

```json
{
  "case_id": "P3_piano_noise",
  "party": "孙某",
  "text": "他家孩子天天吵到半夜，我要他当面道歉，这个必须做到。"
}
```

响应：

```json
{
  "surface_demand": {
    "literal_demand": "要求当面道歉",
    "axis": "情绪轴",
    "evidence": "我要他当面道歉，这个必须做到"
  },
  "issues": [
    {"issue_code": "apology", "label": "道歉/尊重", "stance": "要", "negotiability": "红线",
     "quote": "我要他当面道歉，这个必须做到"}
  ],
  "hypotheses": [
    {"hypothesis": "…", "evidence": "…", "confidence": "高"}
  ],
  "contrary": {
    "hypothesis": "…", "negates": "…", "evidence": "…",
    "if_true_changes": "…", "falsifier": "…", "confidence": "中"
  },
  "suggested_wording": {
    "text": "…", "suitability": "适合直接说", "why": "…"
  },
  "findings": [
    {"code": "premature_proposal", "severity": "medium", "field": "…", "message": "…", "evidence": "…"}
  ]
}
```

> 注意：`contrary` 可能为 `null`（红队判定"没有真正相反的可能"），
> 前端要显示"红队没找到"，**不能留白**——留白会被当成漏了。

---

## 四、健康检查

### `GET /api/health`

```json
{"status": "ok", "llm": "deepseek-v4-flash", "version": "0.1.0"}
```

---

## 前端必须遵守的两条

1. **不许在前端做判断逻辑。** 状态、严重度、排序全部由后端给。前端只负责显示。
2. **枚举值直接用后端的中文串**，不维护映射表。否则后端加一个值，前端就崩。

---

## 版本

| 日期 | 变更 |
|---|---|
| 2026-10-22 | 首版：cases / simulate / jobs / analyze / health |
| 2026-10-22 | judge 增加 cross_note；rejection_points 改由代码计算（形状不变） |
| 2026-10-24 | 持久化端点；parties 增加可选字段 life_situation |
| 2026-10-25 | **多轮对抗预演**（一·六），成为产品主流程；旧的单轮评估降级为快速扫一眼 |
| 2026-11-03 | 新增 **查法条 / 类案**（二·五），纯 BM25、毫秒级 |
| 2026-11-03 | 新增 **流式跑一轮** `step-stream`（SSE），结果与 `step` 相同 |
| 2026-11-03 | 新增 **流式起草方案** `plan-options-stream`（SSE），写完一份推一份 |
| 2026-11-03 | 新增 **助手**（二·六，SSE），不写方案/不猜反应/不判对错 |
| 2026-12-01 | 移除旧原型：`/api/simulate`、`/api/jobs/{id}`、`/api/runs/{id}`、`/api/analyze`；Python 不再提供 `/api/*` |
