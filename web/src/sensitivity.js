/**
 * 敏感度扫描（P6）的默认底线生成。
 *
 * 抽成纯函数是为了能单测 —— 这个逻辑决定了「扫哪几条」，
 * 生成错了，整张表的对比就没有意义。
 *
 * ⚠️ 只替换**第一个**数字：一条底线里可能还有别的数字（期限、次数），
 * 那些不能跟着动 —— 一次只改一个变量，扫描才说得清。
 */

const NUMBER = /\d+(?:\.\d+)?/

/** 底线里的第一个数字（没有就返回空串） */
export function firstNumber(s) {
  const m = String(s || '').match(NUMBER)
  return m ? m[0] : ''
}

/**
 * 取整步长：金额越大，越不该出现 19837 这种数。
 * 2000 → 10，22000 → 100，500 → 1。
 */
export function niceStep(n) {
  if (n >= 10000) return 100
  if (n >= 1000) return 10
  return 1
}

/**
 * 围绕原来的数字生成四条默认底线：0.9 / 1 / 1.25 / 1.5 倍。
 * 比如「最多赔 2000 元」→ 1800 / 2000 / 2500 / 3000。
 *
 * 没有数字就只保留原句，其余留空 —— 让调解员自己写两条不同的说法。
 */
export function defaultBottomLines(text) {
  const src = String(text || '')
  const n = Number(firstNumber(src))
  if (!src.trim() || !Number.isFinite(n) || n <= 0) {
    return [src, '', '', '']
  }
  const step = niceStep(n)
  return [0.9, 1, 1.25, 1.5].map((f) =>
    src.replace(NUMBER, String(Math.round((n * f) / step) * step)))
}

/** 表头 / 摘要里的短标签：优先用数字，没有数字就用前几个字 */
export function labelOf(value, max = 10) {
  const n = firstNumber(value)
  if (n) return n
  const s = String(value || '').trim()
  return s.length > max ? s.slice(0, max) + '…' : s
}
