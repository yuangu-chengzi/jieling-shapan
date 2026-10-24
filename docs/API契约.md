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

## 二、方案预演（异步）

预演一次约 **50–60 秒**（3 次模型调用）。**必须异步**，不能做成点了转圈等。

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

## 三、单句分析（同步）

给调解员输入一句话，看争点拆解和翻译。**约 2 次调用，10~15 秒**，同步返回。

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
