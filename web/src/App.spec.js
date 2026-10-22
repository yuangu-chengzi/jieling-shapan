/**
 * 冒烟测试：把 App 真的挂起来跑一遍。
 *
 * 为什么需要它：这个会话里**无头浏览器起不来**，看不到页面。
 * jsdom 挂载至少能抓到两类致命问题：
 *   1. 模板里引用了不存在的东西（渲染直接抛错）
 *   2. 数据形状和后端对不上（读 undefined.xxx）
 *
 * 它不能替代人眼看样式，只能保证"页面不会白屏"。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import App from './App.vue'

const CASE = {
  case_id: 'P3',
  title: '练琴噪音',
  summary: '楼下要求道歉。',
  parties: [
    { role: '甲方', name: '孙某', position: '我要他道歉' },
    { role: '乙方', name: '赵某', position: '绝不道歉' },
  ],
  plan: [
    { clause_id: '1', text: '九点前结束练琴。' },
    { clause_id: '2', text: '加装隔音垫。' },
  ],
}

const DONE_JOB = {
  job_id: 'j1',
  status: 'done',
  step: 'done',
  step_label: '完成',
  progress: 1,
  error: null,
  result: {
    party_a: {
      role_key: '甲方', name: '孙某', overall: '可以接受',
      bottom_line_hint: '道歉必须有',
      reactions: [
        { clause_id: '1', verdict: '接受', reason: '好', what_would_change: '无条件接受', evidence: 'e' },
      ],
    },
    party_b: {
      role_key: '乙方', name: '赵某', overall: '不道歉',
      bottom_line_hint: '绝不道歉',
      reactions: [
        { clause_id: '1', verdict: '拒绝', reason: '不想改', what_would_change: '没条件', evidence: 'e' },
      ],
    },
    judge: {
      overall: '谈不成',
      next_move: '先动第 1 条',
      rejection_points: [
        { clause_id: '1', raised_by: '赵某', point: '拒绝', severity: 'deal_breaker', fix: '改成书面说明' },
      ],
    },
    warnings: ['孙某 对每一条都接受，请核对'],
  },
}

function mockFetch() {
  return vi.fn(async (url) => {
    const u = String(url)
    const ok = (body) => ({ ok: true, status: 200, json: async () => body })
    if (u.includes('/api/health')) return ok({ status: 'ok', llm: 'deepseek-v4-flash' })
    if (u.includes('/api/cases/P3')) return ok(CASE)
    if (u.includes('/api/cases')) return ok({ cases: [{ ...CASE, clause_count: 2 }] })
    if (u.includes('/api/simulate')) return { ok: true, status: 202, json: async () => ({ job_id: 'j1' }) }
    if (u.includes('/api/jobs/')) return ok(DONE_JOB)
    throw new Error('未预期的请求：' + u)
  })
}

async function mountApp() {
  const wrapper = mount(App, { global: { plugins: [ElementPlus] } })
  await flushPromises()
  await flushPromises()
  return wrapper
}

describe('App 冒烟', () => {
  beforeEach(() => {
    global.fetch = mockFetch()
  })

  it('加载后能渲染出案情和条款', async () => {
    const w = await mountApp()
    expect(w.text()).toContain('练琴噪音')
    expect(w.text()).toContain('楼下要求道歉')
    expect(w.text()).toContain('九点前结束练琴')
  })

  it('渲染双方姓名，不把角色写成 party_a', async () => {
    const w = await mountApp()
    const t = w.text()
    expect(t).toContain('孙某')
    expect(t).toContain('赵某')
    expect(t).not.toContain('party_a')
  })

  it('推演完成后显示结论、打回点、检查提示', async () => {
    const w = await mountApp()
    // 点「开始推演」
    const btn = w.findAll('button').find((b) => b.text().includes('开始推演'))
    expect(btn).toBeTruthy()
    await btn.trigger('click')
    await flushPromises()
    // 轮询是 1.5s 一次，直接手动推进
    await new Promise((r) => setTimeout(r, 1600))
    await flushPromises()

    const t = w.text()
    expect(t).toContain('谈不成')
    expect(t).toContain('改成书面说明')
    expect(t).toContain('请核对')
    // 有条款被拒绝，卡片上应显示「拒绝」
    expect(t).toContain('拒绝')
  })
})
