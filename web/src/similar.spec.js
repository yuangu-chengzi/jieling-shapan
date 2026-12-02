/**
 * 争点名归并：历次对比 / 分叉对比 / 敏感度扫描共用同一套规则。
 */
import { describe, expect, it } from 'vitest'
import { similar } from './similar'

describe('similar', () => {
  it('同一争点的长短叫法归并', () => {
    expect(similar('赔偿金额', '金额')).toBe(true)
    expect(similar('赔偿金额', '赔偿')).toBe(true)
    expect(similar('付款期限', '期限')).toBe(true)
  })

  it('同义不同字也归并（致歉 / 道歉、补偿 / 赔偿）', () => {
    expect(similar('书面致歉', '道歉形式')).toBe(true)
    expect(similar('补偿款金额', '赔偿金额')).toBe(true)
    expect(similar('维修期限', '修复期限')).toBe(true)
  })

  it('短词不吞长词', () => {
    expect(similar('支付方式与期限', '期限')).toBe(false)
    expect(similar('逾期强制执行', '执行')).toBe(false)
  })

  it('明显不同 / 空值不合并', () => {
    expect(similar('赔偿金额', '道歉')).toBe(false)
    expect(similar('', '金额')).toBe(false)
    expect(similar('赔偿金额', '')).toBe(false)
  })
})
