/**
 * 争点三态的显示与「差多少」。
 *
 * 重点不是解析器多强，而是**拿不准时返回 null** ——
 * 错一个差值，比不显示更糟。
 */
import { describe, expect, it } from 'vitest'
import { gapHint, numOf, overlapText, ovTip } from './overlap'

describe('overlapText', () => {
  it('说结论，不说「有没有」', () => {
    expect(overlapText('有')).toBe('能谈拢')
    expect(overlapText('没有')).toBe('谈不拢')
    expect(overlapText('需要新变量')).toBe('要加条件')
    expect(overlapText('')).toBe('没谈到')
    expect(overlapText(null)).toBe('没谈到')
  })
})

describe('ovTip', () => {
  it('直接给两边原话，去掉括号里的证据', () => {
    expect(ovTip({
      a_needs: '一万元，一分不能少（第3轮）',
      b_offers: '最多2000元（第3轮）',
    }, '没有')).toBe('甲要：一万元，一分不能少\n乙给：最多2000元')
  })

  it('没写 / 没谈到就不出 tooltip', () => {
    expect(ovTip(null, '有')).toBe('')
    expect(ovTip({ a_needs: '', b_offers: '' }, '有')).toBe('')
    expect(ovTip({ a_needs: '一万', b_offers: '两千' }, null)).toBe('')
  })
})

describe('numOf', () => {
  it('常见金额写法', () => {
    expect(numOf('一万元，一分不能少（第3轮）')).toBe(10000)
    expect(numOf('最多2000元（第3轮）')).toBe(2000)
    expect(numOf('1.2万元')).toBe(12000)
    expect(numOf('两千')).toBe(2000)
    expect(numOf('一千八')).toBe(1800)
    expect(numOf('一万零五百元')).toBe(10500)
  })

  it('括号和「内部」后面的数字不算出价', () => {
    expect(numOf(
      '未明确出价，仅表示「先凑一部分」（第3轮），内部立场为「一万块这个数没松，我不接」'
    )).toBeNull()
    expect(numOf('最多2000元（第3轮），但内部底线是不赔钱')).toBe(2000)
  })

  it('不是金额就不猜', () => {
    expect(numOf('先凑一部分')).toBeNull()
    expect(numOf('第3轮')).toBeNull()
    expect(numOf('2024年')).toBeNull()
  })
})

describe('gapHint', () => {
  it('两个数都抠得出 → 差多少', () => {
    expect(gapHint({
      a_needs: '一万元，一分不少（第1轮）',
      b_offers: '最多2000元（第3轮）',
    })).toBe('差 8,000')
  })

  it('乙没报数 / 给的是非数字', () => {
    expect(gapHint({
      a_needs: '一万元，一分不能少（第3轮）',
      b_offers: '未明确出价，仅表示「先凑一部分」（第3轮），内部立场为「一万块这个数没松」',
    })).toBe('乙没报数')
    expect(gapHint({
      a_needs: '一万元',
      b_offers: '先凑一部分',
    })).toBe('乙给的是非数字')
    expect(gapHint({
      a_needs: '一万元',
      b_offers: '内部底线是不赔钱',
    })).toBe('乙没报数')
  })

  it('拿不准 / 数据不一致 → 不显示', () => {
    expect(gapHint(null)).toBe('')
    expect(gapHint({ a_needs: '一万元', b_offers: '12000元' })).toBe('')
    expect(gapHint({ a_needs: '还没表态', b_offers: '2000元' })).toBe('')
  })
})
