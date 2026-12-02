/**
 * 分叉对比的组件级测试。
 *
 * 守两件容易回归的事：
 *   1. 只改「公开立场」也能认出两支的差别（曾经只比 bottom_line）
 *   2. 两支对同一争点叫法不同时，要归并成一行，不能各缺一半
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ForkCompare from './ForkCompare.vue'

vi.mock('../api', () => ({
  api: { listForks: vi.fn() },
}))

import { api } from '../api'

const persona = (position, bottom = '不低于两千') => ({
  甲方: { name: '郭某', position, bottom_line: bottom, notes: '' },
  乙方: { name: '戴某', position: '可以赔钱', bottom_line: '绝不书面道歉', notes: '' },
})

const branch = (id, label, position, extra = {}) => ({
  neg_id: id,
  branch_label: label,
  status: 'running',
  max_rounds: 3,
  party_count: 2,
  fork_at: 2,
  plan: [],
  turns: [{}, {}],
  personas: persona(position),
  ...extra,
})

async function mountCompare(forks) {
  api.listForks.mockResolvedValue({ forks })
  const w = mount(ForkCompare, {
    props: { source: { neg_id: 'n_src' }, modelValue: false },
    global: { plugins: [ElementPlus], stubs: { teleport: true } },
  })
  await w.setProps({ modelValue: true })
  await flushPromises()
  return w
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('ForkCompare', () => {
  it('只改公开立场也能认出差别，不显示「未记录」', async () => {
    const w = await mountCompare([
      branch('n_a', '甲方·原样', '要书面道歉'),
      branch('n_b', '甲方·改后', '可以口头道歉'),
    ])
    const t = w.text()
    expect(t).toContain('差别只在甲方的立场 / 底线')
    expect(t).toContain('要书面道歉')
    expect(t).toContain('可以口头道歉')
    expect(t).not.toContain('（未记录）')
  })

  it('同一争点叫法不同（分摊 / 分担）要归并成一行', async () => {
    const rec = (issue) => ({
      plan: [{ clause_id: '1', text: '鉴定费各半' }],
      why: '',
      zopa: [{ issue, a_needs: '甲方出', b_offers: '各半', overlap: '有', note: '' }],
      unresolved: [],
      next_move: '约双方确认',
    })
    const w = await mountCompare([
      branch('n_a', '甲方·原样', '要书面道歉',
        { status: 'done', recommendation: rec('鉴定费分摊') }),
      branch('n_b', '甲方·改后', '可以口头道歉',
        { status: 'done', recommendation: rec('鉴定费分担') }),
    ])
    expect(w.findAll('.fk-zopa tbody tr')).toHaveLength(1)
    expect(w.text()).toContain('能谈拢')
  })
})
