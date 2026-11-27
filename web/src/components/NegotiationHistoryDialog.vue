<script setup>
/**
 * 这个案子跑过的历次预演，以及**逐争点的对比**。
 *
 * 为什么需要它：方案迭代了一圈（v1 → v2 → v3），最该回答的问题是
 * 「这一版到底好没好」。光看最新一版看不出来 —— 得把每一版
 * 在同一个争点上的接受区间并排放，才知道是哪一条被谈通了。
 *
 * ⚠️ 对比表只用**跑完的**场次。跑一半的没有接受区间，放进来是空列。
 */
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../api'

const props = defineProps({
  caseId: { type: String, required: true },
})
const emit = defineEmits(['open'])
const open = defineModel({ type: Boolean, default: false })

const loading = ref(false)
const error = ref('')
const items = ref([])

watch(open, (v) => { if (v) load() })

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await api.listNegotiations(props.caseId)
    items.value = res.negotiations || []
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

/** 删一场。删之前问一句 —— 预演记录删了就找不回来了 */
async function remove(n) {
  try {
    await ElMessageBox.confirm('删掉这一场预演记录？删了就找不回来了。', '确认删除',
      { type: 'warning', confirmButtonText: '删掉', cancelButtonText: '算了' })
  } catch {
    return
  }
  try {
    await api.deleteNegotiation(n.neg_id)
    items.value = items.value.filter((x) => x.neg_id !== n.neg_id)
    ElMessage.success('已删掉')
  } catch (e) {
    ElMessage.error(e.message)
  }
}

/** 有结论的场次才算得进对比表，按时间正序（v1 → v2 → v3） */
const finished = computed(() =>
  items.value.filter((x) => x.has_recommendation).slice().reverse())

/**
 * 争点名的归并。
 *
 * ⚠️ 不同场次归纳出来的争点名**不一定一样** —— 实测同一件事，
 * 一场写成「修复工期与验收」，另一场写成「修复方案及验收」。
 * 不归并的话，对比表会出现两行各只有一半数据，等于没法比。
 *
 * 归并靠二字片段的重复度（不引第三方库）。**归并后把几种叫法都列出来**，
 * 免得调解员以为那是两个不同的争点。
 */
function similar(a, b) {
  if (a === b) return true
  // ⚠️ 短词吞长词：二字片段对子串天然是 1.0 ——「支付方式与期限」和「期限」
  //    会被并成一行。短的那个不到长的一半就不算（和 ai/app/sensitivity.py 同一套）。
  const [shorter, longer] = a.length <= b.length ? [a, b] : [b, a]
  if (shorter.length >= 2 && longer.includes(shorter)
      && shorter.length / longer.length < 0.5) return false
  const grams = (s) => {
    const o = new Set()
    for (let i = 0; i < s.length - 1; i++) o.add(s.slice(i, i + 2))
    return o
  }
  const A = grams(a)
  const B = grams(b)
  if (!A.size || !B.size) return false
  let hit = 0
  for (const g of A) if (B.has(g)) hit++
  return hit / Math.min(A.size, B.size) >= 0.3
}

const issueGroups = computed(() => {
  const groups = []
  for (const n of finished.value) {
    for (const z of n.zopa || []) {
      let g = groups.find((x) => similar(x.label, z.issue))
      if (!g) {
        g = { label: z.issue, names: [z.issue] }
        groups.push(g)
      } else if (!g.names.includes(z.issue)) {
        g.names.push(z.issue)
      }
    }
  }
  return groups
})

function cell(n, group) {
  return (n.zopa || []).find((z) => group.names.includes(z.issue)) || null
}

/**
 * 这条争点在**第一场和最后一场之间**有没有变（谈通了 / 退回去了）。
 *
 * ⚠️ 只比"重合"这个三态，不去解析甲乙方写的数字 ——
 * 那些是自由文本，抠出个百分比容易抠错，宁可让调解员自己看原话。
 */
const RANK = { 没有: 0, 需要新变量: 1, 有: 2 }

/**
 * 从「甲方最低要求70%（第2轮甲方说70%或80%）」里抠出那个百分数。
 *
 * ⚠️ 只看**第一个括号之前**的部分，而且要求那里**恰好有一个**百分数。
 *    括号里是模型附的证据，可能提到好几个数；硬抠会抠错。
 *    拿不准就返回 null —— 宁可不显示，也不能显示一个错的差值。
 */
function pctOf(text) {
  const head = String(text || '').split(/[（(]/)[0]
  const hits = head.match(/\d+(?:\.\d+)?\s*%/g)
  if (!hits || hits.length !== 1) return null
  return parseFloat(hits[0])
}

/** 这条争点的数值差（甲要的 − 乙给的）。两边都得数得准才算。 */
function gapOf(n, group) {
  const z = cell(n, group)
  if (!z) return null
  const a = pctOf(z.a_needs)
  const b = pctOf(z.b_offers)
  if (a === null || b === null) return null
  return { a, b, gap: Math.round((a - b) * 10) / 10 }
}

/**
 * 第一场 → 最后一场，这个差值有没有变。
 *
 * 为什么值得算：实测里「鉴定费」两场都判「没有重合」，
 * 但甲从 70% 退到 50%、乙从 30% 加到 40%，差距从 40 缩到 10 ——
 * 光看三态徽章完全看不出来，而那恰恰是这一版真正的进展。
 */
function gapTrend(group) {
  const seq = finished.value.map((n) => gapOf(n, group)).filter(Boolean)
  if (seq.length < 2) return null
  const from = seq[0].gap
  const to = seq[seq.length - 1].gap
  if (from === to) return null
  return { from, to, better: to < from }
}

function trend(group) {
  const seq = finished.value
    .map((n) => cell(n, group))
    .filter(Boolean)
    .map((z) => z.overlap)
  if (seq.length < 2) return null
  const first = seq[0]
  const last = seq[seq.length - 1]
  if (first === last) return null
  return { up: (RANK[last] ?? 0) > (RANK[first] ?? 0), text: `${first} → ${last}` }
}

function overlapCls(v) {
  return v === '有' ? 'ov-ok' : v === '没有' ? 'ov-bad' : 'ov-warn'
}

function when(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  const p = (n) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

function viewIt(n) {
  emit('open', n)
  open.value = false
}
</script>

<template>
  <el-dialog v-model="open" title="历次预演" width="900px">
    <div v-if="loading" class="hint">正在读…</div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <template v-if="!loading && items.length">
      <!-- 列表 -->
      <div class="runs">
        <div v-for="n in items" :key="n.neg_id" class="run">
          <span class="r-ver">{{ n.plan_label }}</span>
          <span v-if="n.branch_label" class="r-branch">分叉 · {{ n.branch_label }}</span>
          <span class="r-meta">
            第 {{ n.round_no }} / {{ n.max_rounds }} 轮
            <span v-if="n.status !== 'done'" class="r-live">· 没跑完</span>
          </span>
          <span class="r-time">{{ when(n.created_at) }}</span>
          <el-button size="small" @click="viewIt(n)">打开这一场</el-button>
          <el-button size="small" text @click="remove(n)">删除</el-button>
        </div>
      </div>

      <!-- 对比 -->
      <div v-if="finished.length >= 2" class="cmp">
        <div class="cmp-hd">逐争点接受区间 · 各版并排</div>
        <div class="hint" style="margin-bottom: 8px">
          同一行是同一个争点。看「重合」有没有从<span class="ov ov-bad">没有</span>
          变成<span class="ov ov-ok">有</span> —— 那才是这一版真正谈通的地方。
        </div>
        <div class="tw">
          <table class="tbl">
            <thead>
              <tr>
                <th class="th-issue">争点</th>
                <th v-for="n in finished" :key="n.neg_id">{{ n.plan_label }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="g in issueGroups" :key="g.label">
                <td class="th-issue">
                  {{ g.label }}
                  <div v-if="trend(g)" class="trend" :class="trend(g).up ? 'up' : 'down'">
                    {{ trend(g).up ? '↑ 谈通了' : '↓ 退回去了' }} · {{ trend(g).text }}
                  </div>
                  <div v-if="gapTrend(g)" class="trend" :class="gapTrend(g).better ? 'up' : 'down'">
                    差距 {{ gapTrend(g).from }}% → {{ gapTrend(g).to }}%
                    <span class="trend-note">{{ gapTrend(g).better ? '收窄' : '拉大' }}</span>
                  </div>
                  <div v-if="g.names.length > 1" class="alias">
                    各场叫法：{{ g.names.join(' / ') }}
                  </div>
                </td>
                <td v-for="n in finished" :key="n.neg_id">
                  <template v-if="cell(n, g)">
                    <span class="ov" :class="overlapCls(cell(n, g).overlap)">
                      {{ cell(n, g).overlap }}
                    </span>
                    <div class="ov-det">
                      甲：{{ cell(n, g).a_needs }}<br>
                      乙：{{ cell(n, g).b_offers }}
                    </div>
                  </template>
                  <span v-else class="hint">这次没提</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 还没解决的 -->
        <div class="cmp-hd" style="margin-top: 18px">还没解决的</div>
        <table class="tbl">
          <thead>
            <tr>
              <th class="th-issue">方案</th>
              <th>卡住的</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="n in finished" :key="n.neg_id">
              <td class="th-issue">{{ n.plan_label }}</td>
              <td>
                <span v-if="!(n.unresolved || []).length" class="ok-all">都谈通了</span>
                <ul v-else class="unres">
                  <li v-for="(u, i) in n.unresolved" :key="i">{{ u }}</li>
                </ul>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-else class="hint" style="margin-top: 16px">
        至少要有<b>两场跑完的</b>预演才比得出来。现在
        {{ finished.length }} 场有结论。
      </div>
    </template>

    <div v-else-if="!loading" class="hint">这个案子还没跑过预演。</div>

    <template #footer>
      <el-button @click="open = false">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.runs { display: flex; flex-direction: column; gap: 6px; }
.run {
  display: flex; align-items: center; gap: 12px;
  border: 1px solid var(--border); border-radius: 8px;
  padding: 8px 12px; background: var(--surface);
}
.r-ver {
  font-weight: 600; color: var(--accent-fg); font-size: 13px;
  background: var(--accent-soft); border: 1px solid var(--accent-line);
  padding: 0 9px; border-radius: 4px;
}
.r-meta { font-size: 12px; color: var(--text-2); }
.r-branch {
  font-size: 11px; font-weight: 600; color: var(--warn-fg);
  background: var(--warn-soft); border: 1px solid var(--warn-line);
  padding: 0 7px; border-radius: 4px; white-space: nowrap;
}
.r-live { color: var(--warn-fg); }
.r-time { margin-left: auto; font-size: 12px; color: var(--text-3); }

.cmp { margin-top: 20px; }
.cmp-hd { font-size: 13px; font-weight: 600; margin-bottom: 6px; }

.tw { overflow-x: auto; }
.tbl { width: 100%; border-collapse: collapse; font-size: 12px; }
.tbl th, .tbl td {
  border: 1px solid var(--border); padding: 8px 10px;
  text-align: left; vertical-align: top;
}
.tbl th { background: var(--surface); font-weight: 600; color: var(--text-2); white-space: nowrap; }
.th-issue { width: 110px; font-weight: 600; white-space: nowrap; }

.ov {
  display: inline-block; min-width: 34px; text-align: center;
  padding: 0 7px; border-radius: 999px; font-size: 11px; line-height: 18px;
  border: 1px solid transparent;
}
.ov-ok { background: var(--ok-soft); color: var(--ok-fg); border-color: var(--ok-line); }
.ov-warn { background: var(--warn-soft); color: var(--warn-fg); border-color: var(--warn-line); }
.ov-bad { background: var(--bad-soft); color: var(--bad-fg); border-color: var(--bad-line); }
.ov-det { margin-top: 6px; color: var(--text-3); line-height: 1.6; }
.alias { margin-top: 4px; font-size: 11px; font-weight: 400; color: var(--text-3); white-space: normal; }
.trend { margin-top: 5px; font-size: 11px; font-weight: 600; white-space: nowrap; }
.trend.up { color: var(--ok-fg); }
.trend.down { color: var(--bad-fg); }
.trend-note { font-weight: 400; }

.unres { margin: 0; padding-left: 18px; line-height: 1.8; color: var(--text-2); }
.ok-all { color: var(--ok-fg); }
</style>
