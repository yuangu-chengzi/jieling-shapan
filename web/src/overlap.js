/**
 * 争点三态（有 / 没有 / 需要新变量）的显示与「差多少」。
 *
 * ⚠️ 数据里仍是 `有 / 没有 / 需要新变量`（Python schema 的契约），
 *    这里只负责**界面上的说法**：
 *    `有 → 能谈拢`、`没有 → 谈不拢`、`需要新变量 → 要加条件`、
 *    `null → 没谈到`。**不要改数据。**
 *
 * 「没有」时补一句差多远，是调解员真正想看的东西（差 800 和差 8000
 * 的下一步完全不同）。但 `a_needs / b_offers` 是自由文本，**抠不准就不猜** ——
 * 宁可不显示，也不能显示一个错的差值。
 */

const CN_DIGIT = {
  零: 0, 〇: 0, 一: 1, 二: 2, 两: 2, 三: 3, 四: 4,
  五: 5, 六: 6, 七: 7, 八: 8, 九: 9,
}
const CN_UNIT = { 十: 10, 百: 100, 千: 1000, 万: 10000, 亿: 100000000 }

/** 中文数字 → 数值；认不出返回 null。支持「一千八 = 1800」这种口语尾数。 */
function cnToNumber(raw) {
  let s = String(raw || '')
  if (!s) return null

  // 口语尾数：一千八 / 一万二 / 两百五（前面不能有「零」，一千零八 = 1008）
  let tail = 0
  const tailMatch = s.match(/^(.*[十百千万亿])([一二三四五六七八九两])$/)
  if (tailMatch && !s.includes('零') && !s.includes('〇')) {
    const prefix = tailMatch[1]
    const lower = { 十: 1, 百: 10, 千: 100, 万: 1000, 亿: 10000000 }[prefix.slice(-1)]
    if (lower) {
      tail = CN_DIGIT[tailMatch[2]] * lower
      s = prefix
    }
  }

  let total = 0
  let section = 0
  let number = 0
  let seen = false
  for (const ch of s) {
    if (ch in CN_DIGIT) {
      number = CN_DIGIT[ch]
      seen = true
      continue
    }
    const unit = CN_UNIT[ch]
    if (unit === undefined) return null
    seen = true
    if (unit === 10000 || unit === 100000000) {
      section = (section + (number || 0)) * unit
      total += section
      section = 0
    } else {
      section += (number || 1) * unit
    }
    number = 0
  }
  return seen ? total + section + number + tail : null
}

/**
 * 只看**第一处括号 / 「内部」之前**。
 *
 * 后面往往跟着「（第3轮：…）」或「内部立场为…」——里面的数字不是出价。
 * 例如「未明确出价…内部立场为『一万块这个数没松』」：不能把一万当成报价。
 */
function head(raw) {
  let s = String(raw || '')
  for (const cut of ['（', '(', '内部']) {
    const i = s.indexOf(cut)
    if (i >= 0) s = s.slice(0, i)
  }
  return s
}

/**
 * 从自由文本里抠一个金额；抠不准返回 null。
 *
 * 只认带单位（元/块）或带大单位（百/千/万/亿）的数：
 * 「第3轮」「2024年」「一分不能少」里的数字都不算。
 */
export function numOf(raw) {
  let s = head(raw).replace(/[,，\s]/g, '')
  if (!s) return null

  const found = new Set()

  // 阿拉伯数字：2000元 / 1.2万元 / 2000块
  for (const m of s.matchAll(/(\d+(?:\.\d+)?)(万|千|百)?(元|块)?/g)) {
    if (!m[2] && !m[3]) continue          // 光秃秃的数字不算
    const mul = m[2] ? { 万: 10000, 千: 1000, 百: 100 }[m[2]] : 1
    found.add(Number(m[1]) * mul)
  }

  // 中文数字：一万元 / 两千 / 一万块 / 五百元
  for (const m of s.matchAll(/([零〇一二三四五六七八九十百千万亿两]+)(元|块)?/g)) {
    // 「1.2万元」里的「万元」是阿拉伯金额的一部分，不能再算一遍
    if (m.index > 0 && /[0-9.]/.test(s[m.index - 1])) continue
    const numStr = m[1]
    const hasBig = /[百千万亿]/.test(numStr)
    if (!m[2] && !hasBig) continue        // 「一分」这种不算
    const n = cnToNumber(numStr)
    if (n !== null) found.add(n)
  }

  if (found.size !== 1) return null       // 没抠到，或抠到多个（拿不准）
  return [...found][0]
}

export function fmt(n) {
  return Number(n).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
}

/**
 * 「没有」后面那句差多远。
 *
 * 两个数都抠得出 → `差 8,000`；
 * 乙没给数 → `乙没报数`（明确说没出价）；
 * 乙说了但不是一个数 → `乙给的是非数字`；
 * 甲没给数 / 差不是正数 → 什么都不说，绝不猜。
 */
export function gapHint(z) {
  if (!z) return ''
  const a = numOf(z.a_needs)
  const b = numOf(z.b_offers)
  if (a === null) return ''

  if (b !== null) {
    const diff = a - b
    return diff > 0 ? `差 ${fmt(diff)}` : ''
  }

  const bHead = head(z.b_offers).trim()
  if (!bHead || /未明确出价|没报|未报|没有出价|未出价/.test(bHead)) {
    return '乙没报数'
  }
  return '乙给的是非数字'
}

/**
 * 三态的界面说法。**数据值不变，只改显示。**
 *
 * ⚠️ 不用「有 / 没有」：`有` 是动词性判断，脱离宾语会被读成
 * 「有这个争点」而不是「有重合」；`没有` 更危险，会被读成
 * 「没有问题了」。换成直接描述结论的词，才不会把意思读反。
 */
export function overlapText(v) {
  if (v === '有') return '能谈拢'
  if (v === '没有') return '谈不拢'
  if (v === '需要新变量') return '要加条件'
  if (v == null || v === '') return '没谈到'
  return v
}

/**
 * 单元格 tooltip：直接给两边原话，**不解析、不猜**。
 *
 * `a_needs / b_offers` 是模型写的一句话，括号里通常是证据或轮次，
 * 可能带别的数字 —— 去掉括号再显示，避免误解成出价。
 */
export function ovTip(z, v) {
  if (!z || v == null) return ''
  const strip = (s) => String(s || '').replace(/[（(].*$/, '').trim()
  const a = strip(z.a_needs) || '没写'
  const b = strip(z.b_offers) || '没写'
  if (a === '没写' && b === '没写') return ''
  return `甲要：${a}\n乙给：${b}`
}
