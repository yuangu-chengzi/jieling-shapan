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
  plan_id: 'p_1', plan_label: 'v1',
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
  position: '赔偿不能就这么算了', acceptable_if: '还不能',
  conceded: '同意当面向赵某口头致歉',
  // ⚠️ 盲评里调解员指出的那个假让步：方某底线写着「绝不道歉」，这一轮却让了致歉
  concession_source: '主动给的', concession_risk: '道歉',
  probing: '试探对方对赔偿的态度',
}

/** 两场跑完的推演：同一争点从「没有重合」变成「有」—— 对比表要看得出来的就是这件事 */
const HISTORY = [
  {
    neg_id: 'n_2', plan_label: 'v2', status: 'done', round_no: 4, max_rounds: 4,
    created_at: '2026-10-26T10:30:00+08:00', has_recommendation: true,
    zopa: [{ issue: '道歉形式', a_needs: '书面道歉', b_offers: '书面可以', overlap: '有', note: '' }],
    unresolved: [], next_move: '约双方签字',
  },
  {
    neg_id: 'n_1', plan_label: 'v1', status: 'done', round_no: 6, max_rounds: 6,
    created_at: '2026-10-26T10:00:00+08:00', has_recommendation: true,
    zopa: [{ issue: '道歉形式', a_needs: '当面道歉', b_offers: '不认错', overlap: '没有', note: '' }],
    unresolved: ['道歉的字面定义'], next_move: '分头沟通',
  },
]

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
    // ⚠️ 代码扫出来的「这条是推演出来的折中，当事人没答应过」
    caution: [
      { clause_id: '2', kind: '要先确认',
        message: '第 2 条里出现了「道歉」，而「赵某（乙方）」的角色设定里写着绝不让' },
    ],
  },
}

let patchCalls = []
let stepCount = 0
let jobStore = {}
/** 最近一次 createNegotiation 返回的那场 —— 后续 job 结果要沿用它的 plan/plan_id */
let currentNeg = EMPTY_NEG

function mockFetch() {
  return vi.fn(async (url, opts = {}) => {
    const u = String(url)
    const method = opts.method || 'GET'
    const ok = (body, status = 200) => ({ ok: true, status, json: async () => body })

    if (method === 'PATCH' && u.includes('/personas')) {
      return ok({ ...EMPTY_NEG, personas: { ...EMPTY_NEG.personas,
        乙方: { ...EMPTY_NEG.personas.乙方, bottom_line: '改过了' } } })
    }
    // 开推演时自动存的那一版
    if (u.includes('/cases/c_1/plans') && method === 'POST') {
      const body = JSON.parse(opts.body || '{}')
      return ok({
        plan_id: 'p_rec', version: 2, note: body.note || '',
        clauses: (body.clauses || []).map((c) => ({ ...c })),
      }, 201)
    }
    if (method === 'PATCH') {
      patchCalls.push({ url: u, body: JSON.parse(opts.body) })
      return ok({ case_id: 'c_1' })
    }
    if (u.includes('/api/health')) return ok({ status: 'ok', llm: 'deepseek-v4-flash' })
    // 2026-11-22：助手改成按会话走。开新会话 / 列历史 / 读消息
    if (u.includes('/assistant/sessions') && method === 'POST') {
      return ok({ session_id: 'as_1', case_id: 'c_1', started_at: new Date(0), last_at: new Date(0) })
    }
    if (u.includes('/assistant/sessions')) return ok({ sessions: [], messages: [] })
    if (u.includes('/api/analyze')) {
      return ok({
        surface_demand: { literal_demand: '要求当面道歉', axis: '情绪轴', evidence: '这个必须做到' },
        issues: [{ issue_code: 'apology', label: '道歉/尊重', stance: '要', negotiability: '红线', quote: '这个必须做到' }],
        hypotheses: [], contrary: null,
        suggested_wording: { text: '我理解您要的是一句正式的道歉。', suitability: '适合直接说', why: '只共情' },
        findings: [],
      })
    }
    if (u.includes('/plan-check')) {
      // 2026-11-24：体检改成「逐条打勾」，界面读的是 checklist
      return ok({
        findings: [
          { clause_id: '2', kind: '写了也没用',
            message: '第 2 条里这句给案外人派了活：「物业公司须在7日内修复」' },
        ],
        checklist: [
          { name: '会给案外人派活', hint: '物业、居委会、房管所不受调解协议约束', ok: false,
            items: [{ clause_id: '2',
                      message: '「物业公司须在7日内修复」这一句，是给协议外面的人派的活。' }] },
          { name: '撞法律强制规定', hint: '消防通道、违建这类法律不允许协商折中', ok: true,
            items: [] },
          { name: '撞当事人底线', hint: '条款碰到了角色设定里写死不退的那条', ok: false,
            items: [{ clause_id: '3', message: '第3条出现了「道歉」，而底线写着绝不让。' }] },
        ],
      })
    }
    const PLAN_OPTIONS = [
      { key: 'lean_a', label: '偏向甲方', why: '鉴定费从 6000 提到 9000',
        clauses: [{ clause_id: '1', text: '偏甲的一条。' }] },
      { key: 'balanced', label: '折中', why: '鉴定费各半 7500',
        clauses: [{ clause_id: '1', text: '折中的一条。' }] },
      { key: 'lean_b', label: '偏向乙方', why: '鉴定费降到 5000',
        clauses: [{ clause_id: '1', text: '偏乙的一条。' }] },
    ]

    // 流式起草：先 thinking，再一份份 option，最后 done。
    // 走的是真流（SSE 帧），和 step-stream 一个道理。
    if (u.includes('/plan-options-stream')) {
      const sse = [
        { type: 'thinking', chars: 120 },
        ...PLAN_OPTIONS.map((o, i) => ({ type: 'option', index: i, option: o })),
        { type: 'done', options: PLAN_OPTIONS, warnings: [] },
      ].map((e) => `data:${JSON.stringify(e)}\n\n`).join('')
      return {
        ok: true,
        status: 200,
        body: new ReadableStream({
          start(c) {
            c.enqueue(new TextEncoder().encode(sse))
            c.close()
          },
        }),
        json: async () => ({}),
      }
    }

    if (u.includes('/plan-options')) {
      return ok({ options: PLAN_OPTIONS, warnings: [] })
    }
    if (u.includes('/revise')) {
      return ok({
        plan: {
          plan_id: 'p_2', version: 2, note: '偏甲方 · 由「v1」调整',
          clauses: [{ clause_id: '1', text: '调整后的一条。' }],
        },
        changed: [{ clause_id: '1', kind: '改', before: '九点前结束练琴', after: '调整后的一条。' }],
        why: '第 1 轮甲方强调验收',
        deltas: [{ target: '练琴时间', before: '无', after: '九点', favors: '甲方' }],
      })
    }
    if (u.endsWith('/negotiations') && method === 'GET') return ok({ negotiations: HISTORY })
    if (u.endsWith('/negotiations') && method === 'POST') {
      stepCount = 0
      jobStore = {}
      const body = JSON.parse(opts.body || '{}')
      currentNeg = {
        ...EMPTY_NEG,
        plan: body.plan || EMPTY_NEG.plan,
        plan_id: body.plan_id || null,
        plan_label: body.plan_id ? 'v1' : 'v2',
      }
      return ok(currentNeg, 201)
    }
    if (/\/negotiations\/n_\d+$/.test(u) && method === 'GET') return ok(FINISHED_NEG)

    // 任务队列（P4）：丢任务拿 job_id，轮询拿最新状态
    if (u.includes('/negotiations/n_1/jobs/step') && method === 'POST') {
      stepCount += 1
      const turns = Array.from({ length: stepCount }, (_, i) => ({
        ...TURN, round_no: Math.floor(i / 2) + 1,
      }))
      const id = 'j_step_' + stepCount
      jobStore[id] = { ...currentNeg, round_no: Math.ceil(stepCount / 2), turns }
      return ok({ job_id: id })
    }
    if (u.includes('/negotiations/n_1/jobs/finish') && method === 'POST') {
      return ok({ job_id: 'j_fin_1' })
    }
    if (u.includes('/negotiation-jobs/') && method === 'GET') {
      const id = u.split('/').pop()
      if (id === 'j_fin_1') return ok({ status: 'done', job_id: id, negotiation: FINISHED_NEG })
      const neg = jobStore[id]
      if (!neg) return ok({ status: 'error', message: '没有这个任务' })
      return ok({ status: 'done', job_id: id, negotiation: neg })
    }

    // 流式：必须返回**真的带 body 的流**，而且按 SSE 帧（`data:…\n\n`）切。
    // 返回普通 JSON 的话，前端解不出事件 —— 表现是「转圈转到天荒地老」，
    // 这跟线上出问题时的样子一模一样，所以这里要照真协议来。
    if (u.includes('/negotiations/n_1/step-stream')) {
      stepCount += 1
      const turns = Array.from({ length: stepCount }, (_, i) => ({
        ...TURN, round_no: Math.floor(i / 2) + 1,
      }))
      const payload = { type: 'turn', ...currentNeg, round_no: Math.ceil(stepCount / 2), turns }
      const sse = [
        { type: 'delta', speech: '先说半句' },
        payload,
      ].map((e) => `data:${JSON.stringify(e)}\n\n`).join('')
      return {
        ok: true,
        status: 200,
        body: new ReadableStream({
          start(c) {
            c.enqueue(new TextEncoder().encode(sse))
            c.close()
          },
        }),
        json: async () => ({}),
      }
    }

    // 一次 step = 一个人说一句。累积着返回，才测得出「一轮两句」
    if (u.includes('/negotiations/n_1/step')) {
      stepCount += 1
      const turns = Array.from({ length: stepCount }, (_, i) => ({
        ...TURN, round_no: Math.floor(i / 2) + 1,
      }))
      return ok({ ...currentNeg, round_no: Math.ceil(stepCount / 2), turns })
    }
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

/** 选 v1 作为起点，再开一场推演。现在没这一步是开不了的 —— 起点必须自己定。 */
async function startNeg(w) {
  await w.find('.ver').trigger('click')
  await flushPromises()
  await w.findAll('button').find((b) => b.text().includes('开始沙盘推演')).trigger('click')
  await flushPromises()
}

describe('App 冒烟', () => {
  beforeEach(() => {
    patchCalls = []
    stepCount = 0
    global.fetch = mockFetch()
  })

  it('首页是案子列表', async () => {
    const w = await mountApp()
    const t = w.text()
    expect(t).toContain('案子')
    expect(t).toContain('练琴噪音')
  })

  it('点开案子进工作台，先让人定起点方案，不自动选版本', async () => {
    const w = await mountApp()
    await openCase(w)
    const t = w.text()
    expect(t).toContain('楼下要求道歉')       // 案情
    expect(t).toContain('孙某')               // 当事人
    expect(t).toContain('沙盘推演')
    // ⭐ 回归：一进来不能已经默认选了某一版
    expect(t).toContain('先定这次要谈的方案')
    expect(t).toContain('自动生成')
    expect(t).toContain('手动生成')
    expect(t).toContain('已经存过的版本')     // v1 摆在这里等人点
    expect(t).not.toContain('九点前结束练琴') // 还没选，条款不该出现
    const startBtn = w.findAll('.neg-bar button').find((b) => b.text().includes('开始沙盘推演'))
    expect(startBtn.attributes('disabled')).toBeDefined()
    expect(t).not.toContain('party_a')
  })

  it('选好起点后条款出现，开一场推演并跑一轮', async () => {
    const w = await mountApp()
    await openCase(w)

    await w.find('.ver').trigger('click')     // 选 v1
    await flushPromises()
    expect(w.text()).toContain('本次推演围绕这份方案')
    expect(w.text()).toContain('九点前结束练琴')   // 选完才看得到条款

    await w.findAll('button').find((b) => b.text().includes('开始沙盘推演')).trigger('click')
    for (let i = 0; i < 4; i++) await flushPromises()

    // ⭐ 2026-11-22：点开推演就直接跑第一轮，不用再点一次「下一轮」
    let t = w.text()
    expect(t).toContain('下一轮')          // 跑完第一轮后按钮还在
    expect(t).toContain('改角色设定')
    expect(t).toContain('本次推演用的是')     // 必须说清谈的是哪一版
    expect(t).toContain('v1')
    expect(w.findAll('.msg').length).toBe(2)   // 第一轮已经跑完
    expect(t).toContain('第 1 轮')
    expect(t).toContain('道歉和调整时间这是必须的')   // 说出口的话
    expect(t).toContain('试探对方对赔偿的态度')       // 内部状态也显示了
    // ⭐ 让步与底线冲突时必须标出来 —— 调解员得知道这条不能当边界用
    expect(t).toContain('超出他说的底线')

    // 再点一次「下一轮」→ 两条，合计四条
    await w.findAll('button').find((b) => b.text().includes('下一轮')).trigger('click')
    for (let i = 0; i < 3; i++) await flushPromises()
    expect(w.findAll('.msg').length).toBe(4)
  })

  it('推演开着的时候条款锁死，改不了（要改先重来）', async () => {
    const w = await mountApp()
    await openCase(w)

    // 没开推演时能改
    await w.find('.ver').trigger('click')
    await flushPromises()
    expect(w.find('.clause textarea').exists()).toBe(true)

    await w.findAll('button').find((b) => b.text().includes('开始沙盘推演')).trigger('click')
    for (let i = 0; i < 4; i++) await flushPromises()

    // ⭐ 2026-11-22：推演一开跑就锁住 —— 调解员的原话是
    // 「你编辑了就得重新推演才生效，那我在这里改方案做什么」
    expect(w.find('.clause textarea').exists()).toBe(false)
    expect(w.text()).not.toContain('存为版本')
  })

  it('出推荐方案后显示逐条方案和接受区间', async () => {
    const w = await mountApp()
    await openCase(w)
    await startNeg(w)

    await w.findAll('button').find((b) => b.text().includes('下一轮')).trigger('click')
    await flushPromises()

    await w.findAll('button').find((b) => b.text().includes('出推荐方案')).trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('推荐方案')
    expect(t).toContain('手写道歉信，不认错')
    expect(t).toContain('道歉形式')
    expect(t).toContain('谈不拢')        // 接受区间里「没有重合」
    expect(t).toContain('分头沟通')      // 下一步
    // ⭐ 问题条款必须标出来，而且要分清是哪一类
    expect(t).toContain('处会被挑')
    expect(t).toContain('得先问清楚')          // 分类标签，不是一句笼统的"会被打回"
    expect(t).toContain('角色设定里写着绝不让')
  })

  it('按推荐方案开下一场后，不再提示左边条款改过', async () => {
    const w = await mountApp()
    await openCase(w)
    await startNeg(w)

    await w.findAll('button').find((b) => b.text().includes('下一轮')).trigger('click')
    await flushPromises()
    await w.findAll('button').find((b) => b.text().includes('出推荐方案')).trigger('click')
    await flushPromises()

    await w.findAll('button').find((b) => b.text().includes('直接按推荐方案再跑一场')).trigger('click')
    await flushPromises()
    await flushPromises()

    const t = w.text()
    // 左边已经切到推荐方案存成的新版，不应该再提示「条款改过了 / 切了版本」
    expect(t).not.toContain('左边已经切到别的方案版本了')
    expect(t).not.toContain('左边的条款改过了')
    expect(t).toContain('本次推演用的是')
  })

  it('方案体检：不用跑推演，直接扫出会打回的条款', async () => {
    const w = await mountApp()
    await openCase(w)

    // ⭐ 2026-11-22：体检入口挪进了解铃助手（顶栏那个按钮）。
    // 之前它挤在方案面板标题行里，用户说太不显眼。
    expect(w.findAll('.panel-hd button').some((b) => b.text().trim() === '体检')).toBe(false)

    await w.find('.ver').trigger('click')      // 选 v1，条款才出现
    await flushPromises()

    // ⚠️ 主页和工作台各有一个「解铃助手」（主页那个没有案子），
    //    这里要点工作台顶栏那个
    await w.findAll('.wb-hd button').find((b) => b.text().includes('解铃助手')).trigger('click')
    await flushPromises()
    await w.findAll('.tools button').find((b) => b.text().includes('方案体检')).trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('方案体检')
    expect(t).toContain('会给案外人派活')          // 标准名
    expect(t).toContain('撞法律强制规定')
    expect(t).toContain('物业公司须在7日内修复')   // 不合格要说理由，且引原文
    expect(t).toContain('2 条不合格')              // 顶上一句话小结
  })

  it('AI 出方案：三份不同倾向的候选，选一份填进方案桌', async () => {
    const w = await mountApp()
    await openCase(w)

    // 方案面板里的「AI 出方案」删掉了（2026-11-24），入口只剩起点区的「自动生成」
    await w.findAll('.start-ways button').find((b) => b.text().includes('自动生成')).trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('AI 起草初始方案')
    expect(t).toContain('偏向甲方')
    expect(t).toContain('偏向乙方')
    expect(t).toContain('鉴定费从 6000 提到 9000')   // why 要显示，光看条款没法选
    // ⭐ 2026-11-22：条款默认收起，只露「标签 + 条数 + 理由」
    expect(t).toContain('1 条')
    expect(t).not.toContain('偏乙的一条')
    await w.findAll('.opt-toggle')[2].trigger('click')   // 展开第三份
    await flushPromises()
    expect(w.text()).toContain('偏乙的一条')

    await w.findAll('button').find((b) => b.text().includes('填入方案桌')).trigger('click')
    await flushPromises()

    expect(w.text()).toContain('偏甲的一条')          // 默认选中第一份
    // 「未保存」那行删掉了 —— 开推演时会自动存一版，草稿这个概念没有了
  })

  it('看完推演能往某一方调方案，改动逐条列出，并直接开下一场', async () => {
    const w = await mountApp()
    await openCase(w)
    await startNeg(w)

    await w.findAll('button').find((b) => b.text().includes('下一轮')).trigger('click')
    await flushPromises()
    await w.findAll('button').find((b) => b.text().includes('出推荐方案')).trigger('click')
    await flushPromises()

    // 2026-11-24：按钮文案改成「推荐方案偏向X」
    const adj = w.findAll('button').find((b) => b.text().includes('偏向孙某'))
    expect(adj).toBeTruthy()
    await adj.trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('方案已调整并存为新版本')
    expect(t).toContain('偏甲方 · 由「v1」调整')
    expect(t).toContain('调整后的一条')          // 新条款
    expect(t).toContain('第 1 轮甲方强调验收')   // 为什么
    // ⭐ 调完不能停在那 —— 已经用新版开了新一场，并跑了第一轮
    expect(t).toContain('本次推演用的是')
    expect(w.findAll('.msg').length).toBeGreaterThan(0)
  })

  it('历次推演：两版的接受区间并排放，看得出哪一条谈通了', async () => {
    const w = await mountApp()
    await openCase(w)

    await w.findAll('button').find((b) => b.text().includes('历次推演')).trigger('click')
    await flushPromises()

    const t = w.text()
    expect(t).toContain('逐争点接受区间')
    expect(t).toContain('道歉形式')          // 争点作为行
    expect(t).toContain('当面道歉')          // v1 的甲方底线
    expect(t).toContain('书面可以')          // v2 的乙方能给
    expect(t).toContain('都谈通了')          // v2 没有遗留
    expect(t).toContain('道歉的字面定义')    // v1 卡住的
    // ⭐ 这一条从「没有」变成「有」，必须显式标出来
    expect(t).toContain('谈通了')
    expect(t).toContain('没有 → 有')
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

})
