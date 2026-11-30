/**
 * 只做一件事：按 docs/API契约.md 调接口。
 *
 * ⚠️ 这里不许有任何业务判断 —— 状态、排序、严重度全部由后端定。
 *    前端只负责显示，否则以后换后端时逻辑会对不上。
 */

const BASE = '/api'

async function req(path, options = {}) {
  const res = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (res.status === 204) return null
  const body = await res.json().catch(() => ({}))
  if (!res.ok) {
    const msg =
      body?.detail?.error?.message || body?.error?.message || `请求失败（${res.status}）`
    throw new Error(msg)
  }
  return body
}

const json = (method, data) => ({ method, body: JSON.stringify(data) })

/**
 * 读 NDJSON / SSE 流。
 *
 * ⚠️ 用 fetch + ReadableStream，**不用 EventSource** ——
 * EventSource 只能发 GET，而这里的接口要 POST 带 negId。
 *
 * ⚠️ 按 `\n\n` 切事件块。SSE 的块可能跨 chunk 断开，
 * 所以没收到空行之前必须先攒着，不能读到一段就解析 —— 实测这样会丢字。
 */
async function readStream(path, onEvent, options = {}) {
  const res = await fetch(BASE + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    const msg =
      body?.detail?.error?.message || body?.error?.message || `请求失败（${res.status}）`
    throw new Error(msg)
  }
  if (!res.body) throw new Error('这个浏览器不支持流式响应')

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let cut
    while ((cut = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, cut)
      buf = buf.slice(cut + 2)
      const data = block
        .split('\n')
        .filter((l) => l.startsWith('data:'))
        .map((l) => l.slice(5).trim())
        .join('\n')
      if (!data) continue
      let ev
      try {
        ev = JSON.parse(data)
      } catch {
        continue   // 心跳、注释、半包 —— 丢掉就行，不值得让整场预演失败
      }
      // ⚠️ 解析的 try 只管解析。onEvent 要放在外面 ——
      // 它里面抛的错（比如后端推来的 error 事件）必须能传出去，
      // 被这个 catch 吞掉的话，界面上就是「转圈转到天荒地老」。
      onEvent(ev)
    }
  }
}

export const api = {
  health: () => req('/health'),

  // 案子
  listCases: () => req('/cases'),
  getCase: (id) => req(`/cases/${id}`),
  createCase: (data) => req('/cases', json('POST', data)),
  patchCase: (id, data) => req(`/cases/${id}`, json('PATCH', data)),
  deleteCase: (id) => req(`/cases/${id}`, { method: 'DELETE' }),

  // 方案版本
  createPlan: (caseId, clauses, note = '') =>
    req(`/cases/${caseId}/plans`, json('POST', { clauses, note })),
  getPlan: (planId) => req(`/plans/${planId}`),
  deletePlan: (planId) => req(`/plans/${planId}`, { method: 'DELETE' }),

  /** 底线写模糊了，让模型按案情补一个数字。**约 3 秒**，只在用户点了才调。 */
  suggestBottomLine: (caseId, role) =>
    req(`/cases/${caseId}/suggest-bottom-line`, json('POST', { role })),

  // AI 起草候选方案。⚠️ 约 30 秒，界面上必须给等待提示。
  // 结果不落库 —— 选中才填进方案桌，再走「存为版本」。
  planOptions: (caseId, count = 3) =>
    req(`/cases/${caseId}/plan-options`, json('POST', { count })),

  /**
   * 起草方案（流式）：**写完一份推一份**。
   *
   * 三份方案是一次模型调用写出来的，所以「已完成 1/3」只能从流里数。
   * `onEvent` 收到 `{type:'writing',index}`（开始写第 n 份）和
   * `{type:'option',index,option}`（第 n 份写完了）。
   * 返回值和 `planOptions` 一样（`{options, warnings}`）。
   */
  planOptionsStream: (caseId, count, onEvent) => {
    let final = null
    return readStream(`/cases/${caseId}/plan-options-stream`, (ev) => {
      if (ev.type === 'error') throw new Error(ev.message || '起草方案失败')
      if (ev.type === 'done') final = ev
      else onEvent(ev)
    }).then(() => final || { options: [], warnings: [] })
  },

  // 方案体检：哪些条款摆上桌会被打回。⚠️ 不调模型，纯规则，几十毫秒。
  planCheck: (caseId, clauses) =>
    req(`/cases/${caseId}/plan-check`, json('POST', { clauses })),

  // 查法条 / 类案。⚠️ 不调模型，纯 BM25，毫秒级。
  // includeOutcome 只在给调解员看时为 true —— 判项进到模拟当事人嘴里就是作弊。
  // ⚠️ 字段名是**下划线**：后端 application.yml 设了 property-naming-strategy: SNAKE_CASE，
  //    发驼峰的话 Jackson 找不到对应字段，**不报错、直接当没传** ——
  //    实测踩过：top_k 和 include_outcome 都被静默忽略。
  lawSearch: (caseId, query, topK = 5, includeOutcome = false) =>
    req(`/cases/${caseId}/law-search`,
        json('POST', { query, top_k: topK, include_outcome: includeOutcome })),

  // ── 解铃助手：按**会话**走（2026-11-22 起）──────────────────────
  //
  // 原来历史是「整个案子的全部消息」，一进案子全长出来。
  // 现在每次打开都是新会话，旧的用 startSession 之外的两个接口去翻。
  // `caseId` 可空 —— 主页那个助手没有案子，只回答通用问题。

  /** 开一个新会话 */
  startAssistantSession: (caseId = null) =>
    req('/assistant/sessions', json('POST', { case_id: caseId })),

  /** 历史会话（最近的在前，带时间和案子标题快照） */
  assistantSessions: () => req('/assistant/sessions'),

  deleteAssistantSession: (sessionId) =>
    req(`/assistant/sessions/${sessionId}`, { method: 'DELETE' }),

  /** 让助手从一段描述里整理出案子（**只整理，不建**） */
  caseDraft: (sessionId, text) =>
    req(`/assistant/sessions/${sessionId}/case-draft`, json('POST', { text })),

  /** 某个会话的消息 */
  assistantMessages: (sessionId) => req(`/assistant/sessions/${sessionId}`),

  /**
   * 问助手。流式，`onDelta(text)` 收到的是**增量片段**（不是整句）。
   * `negId` 是调解员当前看的那场预演 —— 助手靠它拿到「推荐方案」，
   * 不带就只能按最新一场猜（会拿起点方案冒充推荐方案）。
   * 返回最终那条（含 `sources` = 代码查出来的法条原文，和 `warnings`）。
   */
  askAssistant: (sessionId, question, onDelta, negId = '') => {
    let final = null
    return readStream(`/assistant/sessions/${sessionId}/ask`, (ev) => {
      if (ev.type === 'delta') onDelta(ev.text)
      else if (ev.type === 'done') final = ev
      else if (ev.type === 'error') throw new Error(ev.message || '助手没有回答')
    }, { body: JSON.stringify({ question, neg_id: negId }) }).then(() => {
      if (!final) throw new Error('助手没有回答')
      return final
    })
  },

  // 预演
  simulate: (caseId, plan, planId = null) =>
    req('/simulate', json('POST', { case_id: caseId, plan, plan_id: planId })),
  getJob: (id) => req(`/jobs/${id}`),
  getRun: (id) => req(`/runs/${id}`),

  // 单句分析
  analyze: (caseId, party, text) =>
    req('/analyze', json('POST', { case_id: caseId, party, text })),

  // ── 多轮对抗预演 ──
  // plan_id 传的是「这条方案来自哪一版」，服务端据此算出显示用的 plan_label。
  // 手写的方案没有版本，传 null 就行。
  createNegotiation: (caseId, plan, maxRounds = 6, planId = null) =>
    req('/negotiations', json('POST', { case_id: caseId, plan_id: planId, plan, max_rounds: maxRounds })),
  getNegotiation: (negId) => req(`/negotiations/${negId}`),
  /** 进度广播（P4）：另一台机器/另一个标签页跑的时候，这边也能看到「谁正在说」。 */
  negotiationProgress: (negId) => req(`/negotiations/${negId}/progress`),

  // ── 任务队列（P4 完整版）──
  // 丢一句进 Redis，立刻返回 job_id；worker 独立跑，Java 重启也不影响。
  startStepJob: (negId) => req(`/negotiations/${negId}/jobs/step`, { method: 'POST' }),
  startFinishJob: (negId) => req(`/negotiations/${negId}/jobs/finish`, { method: 'POST' }),
  // 注意：不能用 /jobs/{id} —— 那是旧版异步预演的接口
  jobStatus: (jobId) => req(`/negotiation-jobs/${jobId}`),
  stepNegotiation: (negId) => req(`/negotiations/${negId}/step`, { method: 'POST' }),

  /**
   * 流式跑一句。`onDelta(speech)` 收到的是**到目前为止的整句话**，不是增量。
   * 返回值和 `stepNegotiation` 一样 —— 调用方不用改后面的逻辑。
   *
   * ⚠️ `delta` 里的字**还没经过校验**（格式、让步核对、底线冲突都在流结束后做），
   * 所以它只配出现在「正在说」的气泡里，不能拿去算任何东西。
   */
  stepNegotiationStream: (negId, onDelta) => {
    let final = null
    return readStream(`/negotiations/${negId}/step-stream`, (ev) => {
      if (ev.type === 'delta') onDelta(ev.speech)
      else if (ev.type === 'turn') final = ev
      else if (ev.type === 'error') throw new Error(ev.message || '这一轮 AI 没答上来（不是你的问题）')
    }).then(() => {
      if (!final) throw new Error('这一轮 AI 没答上来（不是你的问题）')
      return final
    })
  },
  /**
   * 处理一句被拦下来的越界让步（P2）。
   * decision：accept = 接受风险 / retry = 重跑这一句（加重约束）。
   * 返回同样是一场预演的完整状态；`pending` 还在就是重跑又越界了。
   */
  resumeNegotiation: (negId, decision) =>
    req(`/negotiations/${negId}/resume`, json('POST', { decision })),
  /**
   * 分叉实验（P5）：从第 atTurn **句** 之后分两支，各改一个人设。
   * variants: [{label, role, bottom_line}, {…}]
   */
  createFork: (negId, atTurn, variants, maxRounds = null) =>
    req(`/negotiations/${negId}/forks`,
      json('POST', { at_turn: atTurn, variants, max_rounds: maxRounds })),
  listForks: (negId) => req(`/negotiations/${negId}/forks`),
  /**
   * 敏感度扫描（P6）：只改某一个人的底线，跑 N 条，看结论在哪翻。
   * 返回 job_id，用 `jobStatus` 轮询；done 时 `result` 就是那张表。
   * ⚠️ 一条底线约 15–25 秒；任务在 Python worker 里跑，关页面不停。
   */
  startSensitivity: (negId, party, values, rounds = 2) =>
    req(`/negotiations/${negId}/sensitivity`,
      json('POST', { party, values, rounds })),
  finishNegotiation: (negId) => req(`/negotiations/${negId}/finish`, { method: 'POST' }),
  updatePersona: (negId, patch) =>
    req(`/negotiations/${negId}/personas`, json('PATCH', patch)),
  listNegotiations: (caseId) => req(`/cases/${caseId}/negotiations`),
  deleteNegotiation: (negId) => req(`/negotiations/${negId}`, { method: 'DELETE' }),

  // 看完预演，把方案往某个方向调。lean: toward_a / balanced / toward_b
  // ⚠️ 服务端会**直接存成一个新版本**，返回里带新版本 + 逐条改动（代码 diff 的）
  revisePlan: (negId, lean, note = '', base = 'plan') =>
    req(`/negotiations/${negId}/revise`, json('POST', { lean, note, base })),
}
