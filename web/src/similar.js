/**
 * 争点名归并（和 ai/app/sensitivity.py 的 similar 同一套规则）。
 *
 * 模型同一件事可能一次写「赔偿金额」、一次写「金额」；不归并的话，
 * 历次对比 / 分叉对比会把它们当成两个争点，各缺一半数据。
 *
 * ⚠️ 短词吞长词：二字片段对「子串」天然是 1.0 ——「支付方式与期限」和「期限」
 *    会被并成一行。短的那个不到长的一半就不算。
 */
/** 同一件事的不同叫法先归一，再做二字片段比较。 */
function canon(s) {
  return String(s || '')
    .replace(/致歉|歉意|认错|赔礼|抱歉/g, '道歉')
    .replace(/补偿|赔款|赔付/g, '赔偿')
    .replace(/维修|修好/g, '修复')
}

export function similar(a, b) {
  const x = canon(a).trim()
  const y = canon(b).trim()
  if (!x || !y) return false
  if (x === y) return true
  if (x.length < 2 || y.length < 2) return false

  const [shorter, longer] = x.length <= y.length ? [x, y] : [y, x]
  if (shorter.length / longer.length < 0.5 && longer.includes(shorter)) {
    return false
  }

  const grams = (s) => {
    const out = new Set()
    for (let i = 0; i < s.length - 1; i++) out.add(s.slice(i, i + 2))
    return out
  }
  const A = grams(x)
  const B = grams(y)
  if (!A.size || !B.size) return false
  let hit = 0
  for (const g of A) if (B.has(g)) hit++
  return hit / Math.min(A.size, B.size) >= 0.3
}
