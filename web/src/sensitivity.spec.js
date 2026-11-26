/**
 * 敏感度扫描（P6）的默认底线生成。
 *
 * 这些数决定「扫哪几条」—— 生成错了，整张对比表就没有意义。
 */
import { describe, expect, it } from 'vitest'
import { defaultBottomLines, firstNumber, labelOf, niceStep } from './sensitivity'

describe('defaultBottomLines', () => {
  it('围绕底线里的数字生成 0.9 / 1 / 1.25 / 1.5 倍', () => {
    expect(defaultBottomLines('最多赔 2000 元')).toEqual([
      '最多赔 1800 元',
      '最多赔 2000 元',
      '最多赔 2500 元',
      '最多赔 3000 元',
    ])
  })

  it('大额按 100 取整，不出现零碎数字', () => {
    expect(defaultBottomLines('超过22000我宁可去法院判')).toEqual([
      '超过19800我宁可去法院判',
      '超过22000我宁可去法院判',
      '超过27500我宁可去法院判',
      '超过33000我宁可去法院判',
    ])
  })

  it('只替换第一个数字 —— 期限、次数不能跟着动', () => {
    const out = defaultBottomLines('最多赔 2000 元，3 天内付清')
    expect(out[0]).toBe('最多赔 1800 元，3 天内付清')
    expect(out[3]).toBe('最多赔 3000 元，3 天内付清')
  })

  it('底线里没有数字：只留原句，其余留空让调解员自己写', () => {
    expect(defaultBottomLines('只接受书面道歉')).toEqual(['只接受书面道歉', '', '', ''])
    expect(defaultBottomLines('')).toEqual(['', '', '', ''])
  })
})

describe('小工具', () => {
  it('firstNumber 只取第一个数字', () => {
    expect(firstNumber('超过 22000，分 3 期')).toBe('22000')
    expect(firstNumber('只接受书面道歉')).toBe('')
  })

  it('labelOf 优先用数字，没有数字就截断', () => {
    expect(labelOf('最多赔 1800 元')).toBe('1800')
    expect(labelOf('只接受书面道歉')).toBe('只接受书面道歉')
    expect(labelOf('这一条底线写得很长很长很长很长', 6)).toBe('这一条底线写…')
  })

  it('niceStep 随金额放大', () => {
    expect(niceStep(500)).toBe(1)
    expect(niceStep(2000)).toBe(10)
    expect(niceStep(22000)).toBe(100)
  })
})
