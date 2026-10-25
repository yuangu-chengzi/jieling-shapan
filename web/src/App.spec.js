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
    { role: '甲方', name: '孙某', position: '我要他道歉', bottom_line: '道歉必须有', life_situation: ['倒班/夜班'] },
    { role: '乙方', name: '赵某', position: '绝不道歉', bottom_line: '练琴不能停', life_situation: [] },
  ],
  run_count: 0,
  created_at: '2026-10-24T10:00:00+08:00',
  updated_at: '2026-10-24T10:00:00+08:00',
}

const CASE_DETAIL = {
  ...CASE_SUMMARY,
  plans: [
    {
      plan_id: 'p_1', version: 1, note: '初稿',
      clauses: [
        { clause_id: '1', text: '九点前结束练琴。' },
        { clause_id: '2', text: '加装隔音垫。' },
      ],
    },
  ],
  runs: [],
}

const EMPTY_NEG = {
  neg_id: 'n_1', case_id: 'c_1', status: 'running', max_rounds: 4, round_no: 0,
  plan: CASE_DETAIL.plans[0].clauses,
  personas: {
    甲方: { name: '孙某', role: '甲方', position: '我要他道歉', bottom_line: '道歉必须有', life_situation: [], notes: '' },
    乙方: { name: '赵某', role: '乙方', position: '绝不道歉', bottom_line: '练琴不能停', life_situation: [], notes: '' },
  },
  turns: [],
}

const TURN = {
  round_no: 1, speaker: '甲方',
  speech: '道歉和调整时间这是必须的，但让我放弃赔偿？不行。',
  position: '赔偿不能就这么算了', acceptable_if: '还不能', conceded: '无',
  probing: '试探对方对赔偿的态度',
}

const FINISHED_NEG = {
  ...EMPTY_NEG,
  status: 'done',
  round_no: 1,
  turns: [TURN],
  recommendation: {
    plan: [
      { clause_id: '1', text: '九点前结束练琴' },
      { clause_id: '2', text: '手写道歉信，不认错' },
    ],
    why: '第 1 轮甲方要求道歉，乙方拒绝',
    zopa: [
      { issue: '道歉形式', a_needs: '当面道歉', b_offers: '不认错', overlap: '没有', note: '' },
    ],
    unresolved: ['道歉的字面定义'],
    next_move: '分头沟通',
  },
}

let patchCalls = []

function mockFetch() {
  return vi.fn(async (url, opts = {}) => {
    const u = String(url)
    const method = opts.method || 'GET'
    const ok = (body, status = 200) => ({ ok: true, status, json: async () => body })

    if (method === 'PATCH' && u.includes('/personas')) {
      return ok({ ...EMPTY_NEG, personas: { ...EMPTY_NEG.personas,
        乙方: { ...EMPTY_NEG.personas.乙方, bottom_line: '改过了' } } })
    }
    if (method === 'PATCH') {
      patchCalls.push({ url: u, body: JSON.parse(opts.body) })
      return ok({ case_id: 'c_1' })
    }
    if (u.includes('/api/health')) return ok({ status: 'ok', llm: 'deepseek-v4-flash' })
    if (u.includes('/api/analyze')) {
      return ok({
        surface_demand: { literal_demand: '要求当面道歉', axis: '情绪轴', evidence: '这个必须做到' },
        issues: [{ issue_code: 'apology', label: '道歉/尊重', stance: '要', negotiability: '红线', quote: '这个必须做到' }],
        hypotheses: [], contrary: null,
        suggested_wording: { text: '我理解您要的是一句正式的道歉。', suitability: '适合直接说', why: '只共情' },
        findings: [],
      })
    }
    if (u.endsWith('/negotiations') && method === 'POST') return ok(EMPTY_NEG, 201)
    if (u.includes('/negotiations/n_1/step')) return ok({ ...EMPTY_NEG, round_no: 1, turns: [TURN] })
    if (u.includes('/negotiations/n_1/finish')) return ok(FINISHED_NEG)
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

async function openCase(w) {
  await w.find('.case-card').trigger('click')
  await flushPromises()
  await flushPromises()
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
  })

  it('点开案子进工作台，能看到案情、当事人、方案和对抗预演', async () => {
    const w = await mountApp()
    await openCase(w)
    const t = w.text()
    expect(t).toContain('楼下要求道歉')     // 案情
    expect(t).toContain('孙某')             // 当事人
    expect(t).toContain('九点前结束练琴')   // 方案条款
    expect(t).toContain('对抗预演')         // 新面板
    expect(t).toContain('开始对抗预演')
    expect(t).not.toContain('party_a')
  })

  it('能开一场对抗预演，跑一轮之后对话显示出来', async () => {
    const w = await mountApp()
    await openCase(w)

    const start = w.findAll('button').find((b) => b.text().includes('开始对抗预演'))
    expect(start).toBeTruthy()
    await start.trigger('click')
    await flushPromises()

    // 创建后应该出现「下一轮」和两个人设卡
    expect(w.text()).toContain('下一轮')
    expect(w.text()).toContain('改人设')

    const next = w.findAll('button').find((b) => b.text().includes('下一轮'))
    await next.trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('第 1 轮')
    expect(t).toContain('道歉和调整时间这是必须的')   // 说出口的话
    expect(t).toContain('试探对方对赔偿的态度')       // 内部状态也显示了
  })

  it('出推荐方案后显示逐条方案和接受区间', async () => {
    const w = await mountApp()
    await openCase(w)

    await w.findAll('button').find((b) => b.text().includes('开始对抗预演')).trigger('click')
    await flushPromises()
    await w.findAll('button').find((b) => b.text().includes('下一轮')).trigger('click')
    await flushPromises()

    await w.findAll('button').find((b) => b.text().includes('出推荐方案')).trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('推荐方案')
    expect(t).toContain('手写道歉信，不认错')
    expect(t).toContain('道歉形式')
    expect(t).toContain('没有')          // 接受区间里「没有重合」
    expect(t).toContain('分头沟通')      // 下一步
  })

  it('案子列表里就能编辑，不用点进去', async () => {
    const w = await mountApp()
    const editBtn = w.findAll('.case-card button').find((b) => b.text().trim() === '编辑')
    expect(editBtn).toBeTruthy()
    await editBtn.trigger('click')
    await flushPromises()

    expect(w.text()).toContain('新建案子')       // 没跳进工作台
    const titleInput = w.find('.el-dialog input')
    expect(titleInput.element.value).toBe('练琴噪音')
    await titleInput.setValue('列表里改的')
    await w.findAll('button').find((b) => b.text().trim() === '保存').trigger('click')
    await flushPromises()

    expect(patchCalls.length).toBe(1)
    expect(patchCalls[0].body.title).toBe('列表里改的')
  })

  it('翻译面板能出结果，红队没找到时要明说而不是留白', async () => {
    const w = await mountApp()
    await openCase(w)

    await w.findAll('button').find((b) => b.text().includes('翻译一句话')).trigger('click')
    await flushPromises()

    await w.find('.el-dialog textarea').setValue('这个必须做到')
    await w.findAll('button').find((b) => b.text().includes('看这句话')).trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('要求当面道歉')
    expect(t).toContain('道歉/尊重')
    expect(t).toContain('红队没找到真正相反的可能')
  })
})
