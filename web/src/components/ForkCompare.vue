<script setup>
/**
 * 分叉实验：两支并排跑（P5）。
 *
 * ⚠️ 两支不是两次独立推演 —— 前 `fork_at` 句逐字相同，差别只在一个人设。
 * 所以这里**只展示分叉之后的发言**，共同历史折起来。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { similar } from '../similar'
import { gapHint, overlapText, ovTip } from '../overlap'
import ForkDialog from './ForkDialog.vue'

const props = defineProps({
  source: { type: Object, default: null },
})
const open = defineModel({ type: Boolean, default: false })

const branches = ref([])
const loading = ref(false)
const error = ref('')
const sharedOpen = ref(false)
const busy = reactive({})
const forkCreateOpen = ref(false)

const partyCount = (b) =>
  b?.party_count || Object.keys(b?.personas || {}).length || 2
const roundsDone = (b) =>
  Math.floor((b?.turns || []).length / partyCount(b))
const nameOf = (b, role) => b?.personas?.[role]?.name || role
const branchTurns = (b) => (b?.turns || []).slice(b?.fork_at || 0)
const sharedTurns = computed(() =>
  branches.value.length ? (branches.value[0].turns || []).slice(0, branches.value[0].fork_at) : [])

/** 两支唯一不同的那个人设 —— 立场、底线、备注任一不同都算 */
const roleKey = computed(() => {
  const [a, b] = branches.value
  if (!a || !b) return ''
  return Object.keys(a.personas || {}).find((k) => {
    const x = a.personas[k] || {}
    const y = b.personas[k] || {}
    return (x.bottom_line || '') !== (y.bottom_line || '')
      || (x.position || '') !== (y.position || '')
      || (x.notes || '') !== (y.notes || '')
  }) || ''
})

const canStep = (b) =>
  !!b && b.status !== 'done' && !b.pending &&
  roundsDone(b) < b.max_rounds
const bothDone = computed(() =>
  branches.value.length === 2 &&
  branches.value.every((b) => b.status === 'done' && b.recommendation))

const zopaRows = computed(() => {
  if (!bothDone.value) return []
  // 两支对同一争点的叫法可能不同（「鉴定费分摊 / 鉴定费分担」），
  // 用和历次对比、敏感度扫描同一套归并规则，否则会出现两行各缺一半。
  const groups = []
  for (const b of branches.value) {
    for (const z of b.recommendation.zopa || []) {
      let g = groups.find((x) => similar(x.label, z.issue))
      if (!g) {
        g = { label: z.issue, names: [z.issue] }
        groups.push(g)
      } else if (!g.names.includes(z.issue)) {
        g.names.push(z.issue)
      }
    }
  }
  return groups.map((g) => ({
    issue: g.label,
    cells: branches.value.map((b) =>
      (b.recommendation.zopa || []).find((z) => g.names.includes(z.issue)) || null),
  }))
})

async function load() {
  if (!props.source?.neg_id) return
  loading.value = true
  error.value = ''
  try {
    const res = await api.listForks(props.source.neg_id)
    branches.value = res.forks || []
    sharedOpen.value = false
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

watch(open, (v) => { if (v) load() })

function apply(i, next) {
  branches.value.splice(i, 1, next)
}

function onCreated() {
  forkCreateOpen.value = false
  load()
}

async function doStep(i) {
  const next = await api.stepNegotiation(branches.value[i].neg_id)
  apply(i, next)
  for (const w of next.warnings || []) {
    ElMessage({ message: w, type: 'warning', duration: 7000 })
  }
  return next
}

async function doFinish(i) {
  const next = await api.finishNegotiation(branches.value[i].neg_id)
  apply(i, next)
  return next
}

async function step(b) {
  if (busy[b.neg_id]) return
  const i = branches.value.indexOf(b)
  busy[b.neg_id] = true
  try {
    await doStep(i)
  } catch (e) {
    error.value = e.message
  } finally {
    busy[b.neg_id] = false
  }
}

async function finish(b) {
  if (busy[b.neg_id]) return
  const i = branches.value.indexOf(b)
  busy[b.neg_id] = true
  try {
    await doFinish(i)
  } catch (e) {
    error.value = e.message
  } finally {
    busy[b.neg_id] = false
  }
}

/** 一支跑到终点：到轮数上限就自动出推荐方案。 */
async function runToEnd(b) {
  if (busy[b.neg_id]) return
  const i = branches.value.indexOf(b)
  busy[b.neg_id] = true
  try {
    for (let guard = 0; guard < 20; guard++) {
      const cur = branches.value[i]
      if (!cur || cur.status === 'done' || cur.pending) break
      if (roundsDone(cur) >= cur.max_rounds) {
        await doFinish(i)
        break
      }
      await doStep(i)
    }
  } catch (e) {
    error.value = e.message
  } finally {
    busy[b.neg_id] = false
  }
}

async function stepBoth() {
  for (let i = 0; i < branches.value.length; i++) {
    const b = branches.value[i]
    if (!canStep(b) || busy[b.neg_id]) continue
    busy[b.neg_id] = true
    try {
      await doStep(i)
    } catch (e) {
      error.value = e.message
      break
    } finally {
      busy[b.neg_id] = false
    }
  }
}

async function resume(b, decision) {
  if (busy[b.neg_id]) return
  const i = branches.value.indexOf(b)
  busy[b.neg_id] = true
  try {
    const next = await api.resumeNegotiation(b.neg_id, decision)
    apply(i, next)
    for (const w of next.warnings || []) {
      ElMessage({ message: w, type: 'warning', duration: 7000 })
    }
  } catch (e) {
    error.value = e.message
  } finally {
    busy[b.neg_id] = false
  }
}
</script>

<template>
  <el-dialog v-model="open" title="分叉实验" width="1180px" top="3vh">
    <div v-if="loading" class="hint">正在读两支…</div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <template v-if="!loading && branches.length">
      <div class="fk-top">
        <div class="fk-note">
          同一条对话历史的前 <b>{{ branches[0].fork_at }}</b> 句 → 两条未来。
          差别只在<b>{{ roleKey || '一方' }}</b>的立场 / 底线。
          <span class="fk-shared" @click="sharedOpen = !sharedOpen">
            {{ sharedOpen ? '收起共同历史 ▴' : '看共同历史 ▾' }}
          </span>
        </div>
        <el-button size="small" :disabled="!branches.some(canStep)" @click="stepBoth">
          两边各跑一轮
        </el-button>
        <el-button size="small" type="primary" plain @click="forkCreateOpen = true">
          新建分叉
        </el-button>
      </div>

      <div v-if="sharedOpen" class="fk-shared-box">
        <div v-for="(t, i) in sharedTurns" :key="i" class="fk-shared-msg">
          <b>{{ nameOf(branches[0], t.speaker) }}</b>：{{ t.speech }}
        </div>
      </div>

      <div class="fk-cols">
        <div v-for="(b, idx) in branches" :key="b.neg_id" class="fk-col">
          <div class="fk-hd">
            <span class="fk-tag">{{ idx === 0 ? 'A' : 'B' }}</span>
            <span class="fk-label">{{ b.branch_label }}</span>
            <span class="fk-round">第 {{ roundsDone(b) }} / {{ b.max_rounds }} 轮</span>
          </div>
          <div class="fk-pos">
            <b>立场</b>{{ b.personas[roleKey]?.position || '（未记录）' }}
          </div>
          <div class="fk-bottom">
            <b>底线</b>{{ b.personas[roleKey]?.bottom_line || '（未记录）' }}
          </div>

          <div class="fk-chat">
            <div v-if="!branchTurns(b).length" class="hint">
              还没跑 —— 分叉后的第一句从这里开始。
            </div>
            <div v-for="(t, i) in branchTurns(b).slice(-4)" :key="i" class="fk-msg">
              <b>{{ nameOf(b, t.speaker) }}</b>
              <span class="fk-speech">{{ t.speech }}</span>
            </div>
          </div>

          <div v-if="b.pending" class="fk-pending">
            <div class="fk-pending-hd">
              ⚠️ 这一句越界了：{{ b.pending.speaker }} 让出了「{{ b.pending.conceded }}」
              （{{ b.pending.topic }}）
            </div>
            <div class="fk-pending-acts">
              <el-button size="small" :disabled="busy[b.neg_id]"
                         @click="resume(b, 'retry')">重跑</el-button>
              <el-button size="small" type="primary" :disabled="busy[b.neg_id]"
                         @click="resume(b, 'accept')">接受风险</el-button>
            </div>
          </div>

          <div class="fk-acts">
            <el-button size="small" :loading="busy[b.neg_id]" :disabled="!canStep(b)"
                       @click="step(b)">跑一轮</el-button>
            <el-button size="small" :loading="busy[b.neg_id]" :disabled="!canStep(b)"
                       @click="runToEnd(b)">跑到终点</el-button>
            <el-button size="small" type="primary"
                       :disabled="!b.turns.length || b.status === 'done' || !!b.pending || busy[b.neg_id]"
                       @click="finish(b)">出推荐方案</el-button>
          </div>

          <div v-if="b.recommendation" class="fk-rec">
            <div class="fk-rec-hd">推荐方案</div>
            <ol class="fk-plan">
              <li v-for="c in b.recommendation.plan" :key="c.clause_id">{{ c.text }}</li>
            </ol>
            <div class="fk-next"><b>AI 建议怎么推</b>{{ b.recommendation.next_move }}</div>
          </div>
          <div v-else-if="b.status === 'done'" class="hint">这一支结束了。</div>
        </div>
      </div>

      <!-- 两支都出方案之后，只摊开**逐争点的差别**。
           两份完整方案上面已经并排看过了，这里再抄一遍会把弹窗撑到两屏。 -->
      <div v-if="bothDone" class="fk-sum">
        <div class="fk-sum-hd">两条分支的结论 · 逐争点</div>
        <table v-if="zopaRows.length" class="fk-zopa">
          <thead>
            <tr>
              <th title="争点：双方谈不拢的具体事项">争点</th>
              <th v-for="b in branches" :key="b.neg_id">{{ b.branch_label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in zopaRows" :key="row.issue">
              <td class="fk-issue">{{ row.issue }}</td>
              <td v-for="(z, i) in row.cells" :key="i"
                  :title="ovTip(z, z?.overlap)">
                <template v-if="z">
                  <span class="fk-ov" :class="z.overlap === '有' ? 'ov-ok' : z.overlap === '没有' ? 'ov-bad' : 'ov-warn'">
                    {{ overlapText(z.overlap) }}
                  </span>
                  <span v-if="z.overlap === '没有' && gapHint(z)"
                        class="fk-gap">{{ gapHint(z) }}</span>
                  <div class="fk-zdet">甲：{{ z.a_needs }}<br>乙：{{ z.b_offers }}</div>
                </template>
                <span v-else class="hint" title="不是「谈不拢」，是这一支这一轮没谈到">这一支没谈到</span>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-if="zopaRows.length" class="fk-legend">
          <span class="fk-ov ov-ok">能谈拢</span> 这个争点两支能对上
          <span class="fk-ov ov-bad">谈不拢</span> 这个争点两支对不上
          <span class="fk-ov ov-warn">要加条件</span> 光让 / 加没用 —— 得加别的东西
          <span class="hint">这一支没谈到</span> 这一轮没碰这个争点，不是谈崩了
        </div>
        <div v-else class="hint">两支都还没给出逐争点判定。</div>
      </div>
    </template>

    <div v-else-if="!loading" class="fk-empty">
      <div class="hint">这场推演还没分叉过。</div>
      <el-button type="primary" size="small" @click="forkCreateOpen = true">
        开两条分支
      </el-button>
    </div>

    <template #footer>
      <el-button @click="open = false">关闭</el-button>
    </template>

    <ForkDialog v-model="forkCreateOpen" :neg="source" @created="onCreated" />
  </el-dialog>
</template>

<style scoped>
.fk-empty {
  display: flex; flex-direction: column; align-items: center;
  gap: 10px; padding: 30px 0;
}
.fk-top { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 10px; }
.fk-note { flex: 1; font-size: 13px; line-height: 1.7; color: var(--text-2); }
.fk-shared { color: var(--accent); cursor: pointer; margin-left: 8px; white-space: nowrap; }
.fk-shared-box {
  max-height: 150px; overflow-y: auto; margin-bottom: 10px;
  border: 1px dashed var(--border); border-radius: 8px; padding: 8px 10px;
  background: var(--bg); font-size: 12px; line-height: 1.7; color: var(--text-2);
}
.fk-shared-msg { margin-bottom: 4px; }
.fk-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.fk-col {
  border: 1px solid var(--border); border-radius: 10px; padding: 12px;
  background: var(--surface); display: flex; flex-direction: column; min-width: 0;
}
.fk-hd { display: flex; align-items: center; gap: 8px; }
.fk-tag {
  font-size: 11px; font-weight: 700; color: #fff; background: var(--accent);
  padding: 1px 7px; border-radius: 4px;
}
.fk-label { font-weight: 600; font-size: 14px; }
.fk-round { margin-left: auto; font-size: 12px; color: var(--text-3); }
.fk-pos {
  margin-top: 6px; font-size: 12px; color: var(--text-2);
  background: var(--bg); border-radius: 6px; padding: 5px 8px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.fk-pos b { color: var(--text-3); margin-right: 6px; }
.fk-bottom {
  margin-top: 6px; font-size: 12px; color: var(--text-2);
  background: var(--warn-soft); border-radius: 6px; padding: 5px 8px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.fk-bottom b { color: var(--warn); margin-right: 6px; }
.fk-chat { margin-top: 10px; flex: 1; min-height: 90px; }
.fk-msg { font-size: 12px; line-height: 1.7; margin-bottom: 8px; color: var(--text); }
.fk-speech { color: var(--text-2); }
.fk-acts { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }
.fk-pending {
  margin-top: 8px; border: 1px solid var(--warn); background: var(--warn-soft);
  border-radius: 8px; padding: 8px 10px; font-size: 12px; line-height: 1.6;
}
.fk-pending-hd { color: var(--warn); font-weight: 600; }
.fk-pending-acts { display: flex; gap: 6px; margin-top: 6px; }
.fk-rec { margin-top: 10px; border-top: 1px dashed var(--border); padding-top: 8px; }
.fk-rec-hd { font-size: 13px; font-weight: 600; color: var(--accent); }
.fk-plan { margin: 6px 0; padding-left: 18px; font-size: 12px; line-height: 1.7; }
.fk-next { font-size: 12px; color: var(--text-2); line-height: 1.6; }
.fk-next b { color: var(--accent); margin-right: 6px; }
.fk-sum { margin-top: 16px; border-top: 2px solid var(--accent); padding-top: 12px; }
.fk-sum-hd { font-weight: 600; color: var(--accent); margin-bottom: 8px; }
.fk-zopa { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 12px; }
.fk-zopa th, .fk-zopa td { border: 1px solid var(--border); padding: 6px 8px; text-align: left; vertical-align: top; }
.fk-zopa th { background: var(--surface); font-weight: 600; color: var(--text-2); }
.fk-issue { width: 120px; font-weight: 600; }
.fk-ov {
  display: inline-block; min-width: 34px; text-align: center;
  padding: 0 7px; border-radius: 999px; font-size: 11px; line-height: 18px;
  border: 1px solid transparent;
}
.ov-ok { background: var(--ok-soft); color: var(--ok-fg); border-color: var(--ok-line); }
.ov-warn { background: var(--warn-soft); color: var(--warn-fg); border-color: var(--warn-line); }
.ov-bad { background: var(--bad-soft); color: var(--bad-fg); border-color: var(--bad-line); }
.fk-zdet { margin-top: 4px; color: var(--text-3); line-height: 1.6; }
.fk-legend {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  font-size: 11px; color: var(--text-3); margin-top: 8px;
}
.fk-legend .fk-ov { margin-left: 8px; }
.fk-legend .fk-ov:first-child { margin-left: 0; }
.fk-gap { margin-left: 4px; font-size: 10.5px; color: var(--text-3); }
</style>
