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

  // 预演
  simulate: (caseId, plan, planId = null) =>
    req('/simulate', json('POST', { case_id: caseId, plan, plan_id: planId })),
  getJob: (id) => req(`/jobs/${id}`),
  getRun: (id) => req(`/runs/${id}`),

  // 单句分析
  analyze: (caseId, party, text) =>
    req('/analyze', json('POST', { case_id: caseId, party, text })),

  // ── 多轮对抗预演 ──
  createNegotiation: (caseId, plan, maxRounds = 6) =>
    req('/negotiations', json('POST', { case_id: caseId, plan, max_rounds: maxRounds })),
  getNegotiation: (negId) => req(`/negotiations/${negId}`),
  stepNegotiation: (negId) => req(`/negotiations/${negId}/step`, { method: 'POST' }),
  finishNegotiation: (negId) => req(`/negotiations/${negId}/finish`, { method: 'POST' }),
  updatePersona: (negId, patch) =>
    req(`/negotiations/${negId}/personas`, json('PATCH', patch)),
  listNegotiations: (caseId) => req(`/cases/${caseId}/negotiations`),
}
