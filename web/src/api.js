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
  const body = await res.json().catch(() => ({}))
  if (!res.ok) {
    const msg = body?.detail?.error?.message || body?.error?.message || `请求失败（${res.status}）`
    throw new Error(msg)
  }
  return body
}

export const api = {
  health: () => req('/health'),
  listCases: () => req('/cases'),
  getCase: (id) => req(`/cases/${id}`),
  simulate: (caseId, plan) =>
    req('/simulate', {
      method: 'POST',
      body: JSON.stringify({ case_id: caseId, plan }),
    }),
  getJob: (id) => req(`/jobs/${id}`),
  analyze: (caseId, party, text) =>
    req('/analyze', {
      method: 'POST',
      body: JSON.stringify({ case_id: caseId, party, text }),
    }),
}
