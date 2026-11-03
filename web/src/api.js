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

  // AI 起草候选方案。⚠️ 约 30 秒，界面上必须给等待提示。
  // 结果不落库 —— 选中才填进方案桌，再走「存为版本」。
  planOptions: (caseId, count = 3) =>
    req(`/cases/${caseId}/plan-options`, json('POST', { count })),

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
  stepNegotiation: (negId) => req(`/negotiations/${negId}/step`, { method: 'POST' }),
  finishNegotiation: (negId) => req(`/negotiations/${negId}/finish`, { method: 'POST' }),
  updatePersona: (negId, patch) =>
    req(`/negotiations/${negId}/personas`, json('PATCH', patch)),
  listNegotiations: (caseId) => req(`/cases/${caseId}/negotiations`),

  // 看完预演，把方案往某个方向调。lean: toward_a / balanced / toward_b
  // ⚠️ 服务端会**直接存成一个新版本**，返回里带新版本 + 逐条改动（代码 diff 的）
  revisePlan: (negId, lean, note = '') =>
    req(`/negotiations/${negId}/revise`, json('POST', { lean, note })),
}
