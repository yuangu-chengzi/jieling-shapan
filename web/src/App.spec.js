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
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import App from './App.vue'

const CASE_SUMMARY = {
  case_id: 'c_1',
  title: '练琴噪音',
  summary: '楼下要求道歉。',
  parties: [
    { role: '甲方', name: '孙某', position: '我要他道歉', bottom_line: '道歉必须有' },
    { role: '乙方', name: '赵某', position: '绝不道歉', bottom_line: '练琴不能停' },
  ],
  run_count: 1,
  created_at: '2026-10-24T10:00:00+08:00',
  updated_at: '2026-10-24T10:00:00+08:00',
}

const CASE_DETAIL = {
  ...CASE_SUMMARY,
  plans: [
    {
      plan_id: 'p_1',
      version: 1,
      note: '初稿',
      clauses: [
        { clause_id: '1', text: '九点前结束练琴。' },
        { clause_id: '2', text: '加装隔音垫。' },
      ],
    },
  ],
  runs: [
    { run_id: 'r_1', plan_id: 'p_1', status: 'done', overall: '谈不成',
      rejection_count: 1, created_at: '2026-10-24T11:00:00+08:00' },
  ],
}

const RUN_DETAIL = {
  run_id: 'r_1', case_id: 'c_1', plan_id: 'p_1',
  clauses: [{ clause_id: '1', text: '九点前结束练琴。' }],
  status: 'done',
  created_at: '2026-10-24T11:00:00+08:00',
  result: {
    party_a: {
      role_key: '甲方', name: '孙某', overall: '可以接受', bottom_line_hint: '道歉必须有',
      reactions: [{ clause_id: '1', verdict: '接受', reason: '好', what_would_change: '无条件', evidence: 'e' }],
    },
    party_b: {
      role_key: '乙方', name: '赵某', overall: '不道歉', bottom_line_hint: '绝不道歉',
      reactions: [{ clause_id: '1', verdict: '拒绝', reason: '不想改', what_would_change: '没有', evidence: 'e' }],
    },
    judge: {
      overall: '谈不成',
      next_move: '先动第 1 条',
      cross_note: '第 2 条以第 1 条为前提',
      rejection_points: [
        { clause_id: '1', raised_by: '赵某', point: '直接拒绝', severity: 'deal_breaker', fix: '改成书面说明' },
      ],
    },
    warnings: ['孙某 对每一条都接受，请核对'],
  },
}

let patchCalls = []

function mockFetch() {
  return vi.fn(async (url, opts = {}) => {
    const u = String(url)
    const ok = (body) => ({ ok: true, status: 200, json: async () => body })
    if (opts.method === 'PATCH') {
      patchCalls.push({ url: u, body: JSON.parse(opts.body) })
      return ok({ case_id: 'c_1' })
    }
    if (u.includes('/api/analyze')) {
      return ok({
        surface_demand: { literal_demand: '要求当面道歉', axis: '情绪轴',
                          evidence: '这个必须做到' },
        issues: [{ issue_code: 'apology', label: '道歉/尊重', stance: '要',
                   negotiability: '红线', quote: '这个必须做到' }],
        hypotheses: [],
        contrary: null,
        suggested_wording: { text: '我理解您要的是一句正式的道歉。',
                             suitability: '适合直接说', why: '只共情不评判' },
        findings: [{ code: 'premature_proposal', severity: 'medium',
                     field: 'x', message: '他还在情绪上', evidence: '' }],
      })
    }
    if (u.includes('/api/health')) return ok({ status: 'ok', llm: 'deepseek-v4-flash' })
    if (u.includes('/api/runs/')) return ok(RUN_DETAIL)
    if (/\/api\/cases\/c_1$/.test(u)) return ok(CASE_DETAIL)
    if (u.includes('/api/cases')) return ok({ cases: [CASE_SUMMARY] })
    throw new Error('未预期的请求：' + u)
  })
}

async function mountApp() {
  const w = mount(App, { global: { plugins: [ElementPlus] } })
  await flushPromises()
  await flushPromises()
  return w
}

describe('App 冒烟', () => {
  beforeEach(() => {
    patchCalls = []
    global.fetch = mockFetch()
  })

  it('首页是案子列表', async () => {
    const w = await mountApp()
    const t = w.text()
    expect(t).toContain('案子')
    expect(t).toContain('练琴噪音')
    expect(t).toContain('1 次预演')
  })

  it('点开案子进工作台，能看到案情、当事人、条款', async () => {
    const w = await mountApp()
    await w.find('.case-card').trigger('click')
    await flushPromises()
    await flushPromises()

    const t = w.text()
    expect(t).toContain('楼下要求道歉')
    expect(t).toContain('孙某')
    expect(t).toContain('九点前结束练琴')
    expect(t).toContain('预演历史')
    // 角色标签不能漏成 party_a / party_b
    expect(t).not.toContain('party_a')
  })

  it('点历史记录能把那次预演的结果调出来', async () => {
    const w = await mountApp()
    await w.find('.case-card').trigger('click')
    await flushPromises()
    await flushPromises()

    await w.find('.run-row').trigger('click')
    await flushPromises()
    await flushPromises()

    const t = w.text()
    expect(t).toContain('谈不成')
    expect(t).toContain('改成书面说明')
    expect(t).toContain('第 2 条以第 1 条为前提')
    expect(t).toContain('请核对')
  })

  it('案子列表里就能编辑，不用点进去', async () => {
    const w = await mountApp()
    // 卡片上的「编辑」按钮
    const editBtn = w.findAll('.case-card button').find((b) => b.text().trim() === '编辑')
    expect(editBtn).toBeTruthy()
    await editBtn.trigger('click')
    await flushPromises()

    // 不应该跳进工作台
    expect(w.text()).toContain('新建案子')

    const titleInput = w.find('.el-dialog input')
    expect(titleInput.element.value).toBe('练琴噪音')
    await titleInput.setValue('列表里改的')
    const save = w.findAll('button').find((b) => b.text().trim() === '保存')
    await save.trigger('click')
    await flushPromises()

    expect(patchCalls.length).toBe(1)
    expect(patchCalls[0].body.title).toBe('列表里改的')
  })

  it('能编辑案子，保存时把改动发给后端', async () => {
    const w = await mountApp()
    await w.find('.case-card').trigger('click')
    await flushPromises()
    await flushPromises()

    const btn = w.findAll('button').find((b) => b.text().includes('编辑案子'))
    expect(btn).toBeTruthy()
    await btn.trigger('click')
    await flushPromises()

    // 弹窗里的标题应预填成案子名
    const titleInput = w.find('.el-dialog input')
    expect(titleInput.element.value).toBe('练琴噪音')

    await titleInput.setValue('练琴噪音（改）')
    const save = w.findAll('button').find((b) => b.text().trim() === '保存')
    await save.trigger('click')
    await flushPromises()

    expect(patchCalls.length).toBe(1)
    expect(patchCalls[0].body.title).toBe('练琴噪音（改）')
    // 不能把底线这类字段 PATCH 没了
    expect(patchCalls[0].body.parties[0].bottom_line).toBe('道歉必须有')
  })

  it('翻译面板能出结果，红队没找到时要明说而不是留白', async () => {
    const w = await mountApp()
    await w.find('.case-card').trigger('click')
    await flushPromises()
    await flushPromises()

    const btn = w.findAll('button').find((b) => b.text().includes('翻译一句话'))
    expect(btn).toBeTruthy()
    await btn.trigger('click')
    await flushPromises()

    // 填原话
    const ta = w.find('.el-dialog textarea')
    await ta.setValue('这个必须做到')
    const go = w.findAll('button').find((b) => b.text().includes('看这句话'))
    await go.trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('要求当面道歉')
    expect(t).toContain('道歉/尊重')
    expect(t).toContain('红队没找到真正相反的可能')   // 不能留白
    expect(t).toContain('我理解您要的是一句正式的道歉')
    expect(t).toContain('他还在情绪上')
  })
})
