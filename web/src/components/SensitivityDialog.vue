<script setup>
/**
 * 敏感度扫描（P6）：只改一个人的底线，跑 N 条，看结论在哪一格翻。
 *
 * ⚠️ 扫描是**实验**，不是这一场的对话 —— 它从这场推演的开头重跑前 2 轮，
 * 每条底线各跑一场 + 出一次推荐方案。跑完不改这一场，
 * 结果单独存在推演上（`sensitivity`），刷新还能看。
 *
 * ⚠️ 一条底线约 15–25 秒，四条就是一两分钟。任务在 Python worker 里跑，
 * 关掉页面也继续；重新打开会按 `sensitivity_job_id` 接着轮询。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { gapHint, overlapText, ovTip } from '../overlap'
import { pollJob as pollJobStatus } from '../jobPoll'
import { defaultBottomLines, labelOf as shortLabel } from '../sensitivity'

const props = defineProps({
  negotiation: { type: Object, default: null },
})
const open = defineModel({ type: Boolean, default: false })
const emit = defineEmits(['updated', 'started', 'failed'])

const roles = computed(() => Object.keys(props.negotiation?.personas || {}))
const party = ref('')
const values = ref(['', '', '', ''])

const running = ref(false)
const error = ref('')
const progress = ref(null)
const result = ref(null)
const jobId = ref('')
/** 结果底部「各条底线」看的是哪一条 */
const detailTab = ref('0')
let alive = true
let polling = false

onBeforeUnmount(() => { alive = false })

const persona = computed(() => props.negotiation?.personas?.[party.value] || null)
const bottomLine = computed(() => persona.value?.bottom_line || '')

function resetDefaults() {
  if (!party.value && roles.value.length) {
    party.value = roles.value[0] || roles.value[1]
  }
  values.value = defaultBottomLines(bottomLine.value)
}

const filled = computed(() => values.value.map((v) => v.trim()).filter(Boolean))
const unique = computed(() => [...new Set(filled.value)])
const canScan = computed(() =>
  !!props.negotiation && !running.value && unique.value.length >= 2)

const labelOf = shortLabel

const columns = computed(() => {
  const list = result.value?.values || unique.value
  return list.map((v, i) => ({
    value: v,
    label: labelOf(v),
    // 两条底线数字一样时，列标题会重名 —— 加个序号才是可区分的
    dup: list.filter((x) => labelOf(x) === labelOf(v)).length > 1,
    index: i,
  }))
})

const pct = computed(() => {
  const p = progress.value
  if (!p || !p.n) return 0
  const i = Number(p.i || 0)
  const step = Number(p.step || 0)
  const steps = Number(p.steps || 1)
  if (!i) return 0
  return Math.round(Math.min(1, ((i - 1) + step / steps) / Number(p.n)) * 100)
})

const progressText = computed(() => {
  const p = progress.value
  if (!p) return '正在提交…'
  if (p.status === 'queued') {
    const n = p.total ? `，本次 ${p.total} 条底线` : ''
    return `排队中，等后台开始（前面还有任务）${n}`
  }
  const head = p.value ? `第 ${p.i}/${p.n} 条底线「${labelOf(p.value)}」` : `第 ${p.i || 1}/${p.n || '?'} 条底线`
  if (p.phase === 'analyze') return `${head} · 分析师正在出方案`
  if (p.speaker) return `${head} · ${p.speaker} 第 ${p.round} 轮正在说`
  return head
})

const ovClass = (v) =>
  v === '有' ? 'ov-ok' : v === '没有' ? 'ov-bad' : v === '需要新变量' ? 'ov-warn' : 'ov-none'
const ovText = overlapText

/** 这一列（run i）里，这个争点组对应的 zopa 明细；没有就 null */
function zopaOf(run, it) {
  const names = it.names || [it.issue]
  return (run?.issues || []).find((z) => names.includes(z.issue)) || null
}

// 老结果（加 judgment_flips 之前存的）只有 flips，按「有没有 from/to」分开
const judgmentFlips = computed(() => result.value?.judgment_flips
  ?? (result.value?.flips || []).filter((f) => f.from && f.to))
const presenceFlips = computed(() => result.value?.presence_flips
  ?? (result.value?.flips || []).filter((f) => !(f.from && f.to)))

/**
 * 「翻转」到底翻了什么：说清是哪条底线、从什么变成什么。
 *
 * ⚠️ 不写「有变成了没有」—— 换成「能谈拢 / 谈不拢」之后，
 * 这句话才说得通：提高要价会牺牲另一种让步空间。
 */
function flipWhy(f) {
  const seq = f.sequence || []
  for (let i = 1; i < seq.length; i++) {
    if (seq[i] === seq[i - 1]) continue
    const from = f.flip_from ?? columns.value[i - 1]?.value ?? ''
    const to = f.flip_at ?? columns.value[i]?.value ?? ''
    return `底线写「${labelOf(from)}」时是「${ovText(seq[i - 1])}」，`
      + `换成「${labelOf(to)}」就变成「${ovText(seq[i])}」—— 这条底线对它很关键`
  }
  if (f.from && f.to) {
    return `底线一变，就从「${ovText(f.from)}」变成「${ovText(f.to)}」`
  }
  return ''
}
const failedCount = computed(() =>
  (result.value?.runs || []).filter((r) => !r.ok).length)

function stopPolling() { polling = false }

async function poll(id) {
  polling = true
  try {
    const st = await pollJobStatus(id, {
      intervalMs: 1200,
      // 一条底线 15–25 秒，4 条 + 分析师；8 分钟是上限
      timeoutMs: 8 * 60 * 1000,
      shouldContinue: () => alive && polling,
      onStatus: (s) => {
        if (!alive) return
        if (s.progress) progress.value = s.progress
        if (s.negotiation) emit('updated', s.negotiation)
      },
      errorText: '扫描失败',
      timeoutText: '扫描等了太久，刷新看看（任务可能还在跑）',
    })
    if (st === null) return          // 关窗 / 停止轮询
    if (st.status !== 'done') throw new Error('扫描没有完成')
    result.value = st.result || st.negotiation?.sensitivity || null
    if (!result.value) throw new Error('扫描完成了，但没拿到结果')
    detailTab.value = '0'
    progress.value = null
  } finally {
    polling = false
    running.value = false
  }
}

async function scan() {
  if (!canScan.value) return
  error.value = ''
  result.value = null
  running.value = true
  progress.value = null
  stopPolling()
  try {
    const res = await api.startSensitivity(
      props.negotiation.neg_id, party.value, unique.value)
    if (res.reused) {
      // 后端幂等：这一场已经有一条扫描在排队/在跑，接着看它的
      ElMessage({ message: '这一场已有扫描在跑，接着看它的进度', type: 'info' })
    }
    jobId.value = res.job_id
    emit('started', res.job_id)
    await poll(res.job_id)
  } catch (e) {
    error.value = e.message
    running.value = false
    emit('failed')
  }
}

function onPartyChange() {
  if (!running.value) resetDefaults()
}

watch(open, (v) => {
  if (!v) return
  error.value = ''
  const neg = props.negotiation
  result.value = neg?.sensitivity || null
  jobId.value = neg?.sensitivity_job_id || ''
  progress.value = null
  if (!party.value && roles.value.length) {
    party.value = roles.value[0] || roles.value[1]
  }
  if (neg?.sensitivity_job_id) {
    // 上次没看完的扫描还在跑：接着看，不要重开一个
    running.value = true
    poll(neg.sensitivity_job_id).catch((e) => {
      error.value = e.message
      running.value = false
      emit('failed')
    })
  } else if (!result.value) {
    resetDefaults()
  }
})
</script>

<template>
  <el-dialog v-model="open" title="敏感度扫描" width="980px" top="4vh">
    <div class="ss-intro">
      <span class="ss-tagline">测结论稳不稳</span>
      只改<b>一条底线</b>，从这场推演的开头重跑前
      <b>{{ result?.rounds || 2 }} 轮</b>再出一次推荐方案 ——
      看哪条底线一动，逐争点的判断就翻。
      <span class="ss-warn">扫描不改这一场的对话；一条底线约 15–25 秒。</span>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon
              style="margin-bottom: 10px" />
    <el-alert v-if="result && result.complete === false" type="warning" :closable="false"
              show-icon style="margin-bottom: 10px">
      <template #title>
        有 {{ failedCount }} 条底线没跑出结果，这张表不完整。
        空格子不是「没有」，是「没测到」—— 别拿它当结论。
      </template>
    </el-alert>

    <!-- 设置 -->
    <div v-if="!result && !running" class="ss-form">
      <div class="ss-row">
        <span class="ss-k">改谁的底线</span>
        <el-radio-group v-model="party" size="small" @change="onPartyChange">
          <el-radio-button v-for="r in roles" :key="r" :value="r">{{ r }}</el-radio-button>
        </el-radio-group>
        <span class="ss-hint">当前底线：{{ bottomLine || '（还没写）' }}</span>
      </div>
      <div class="ss-row ss-values">
        <span class="ss-k">换成哪几条</span>
        <div class="ss-inputs">
          <el-input v-for="(v, i) in values" :key="i" v-model="values[i]"
                    size="small" maxlength="200"
                    :placeholder="i < 2 ? '至少填两条不同的底线' : '可留空'" />
        </div>
      </div>
      <div class="ss-hint">
        默认按底线里的第一个数字生成（0.9 / 1 / 1.25 / 1.5 倍）。
        底线里没有数字也没关系 —— 直接写两条不同的说法（比如「只接受书面道歉」/「口头道歉即可」）。
      </div>
    </div>

    <!-- 进度 -->
    <div v-if="running" class="ss-run">
      <div class="ss-run-text">{{ progressText }}</div>
      <el-progress :percentage="pct" :stroke-width="10" />
    </div>

    <!-- 结果 -->
    <template v-if="result">
      <el-alert v-if="judgmentFlips.length" type="warning" :closable="false" show-icon>
        <template #title>
          <b>换了底线，结论就变的有 {{ judgmentFlips.length }} 个争点</b>
        </template>
        <div class="ss-alert-body">
          也就是说：这几条判断不稳，不能当作「一定会这样」。
          <template v-if="judgmentFlips[0]">
            比如「{{ judgmentFlips[0].issue }}」—— 底线写
            {{ labelOf(judgmentFlips[0].flip_from) }} 时 AI 说
            {{ ovText(judgmentFlips[0].from) }}，写到
            {{ labelOf(judgmentFlips[0].flip_at) }} 就变成
            {{ ovText(judgmentFlips[0].to) }}。
          </template>
        </div>
        <details class="ss-flip-detail">
          <summary>展开看每一条怎么变的</summary>
          <div v-for="(f, i) in judgmentFlips" :key="i" class="ss-flip-line">
            {{ f.issue }}：{{ (f.sequence || []).map(ovText).join(' → ') }}
            <span class="ss-flip-where">（第一次变化在 {{ labelOf(f.flip_at) }}）</span>
          </div>
        </details>
      </el-alert>
      <el-alert v-else-if="result.changed" type="info" :closable="false" show-icon>
        <template #title>
          <b>结论没变，但 AI 有时提到、有时没提到</b>
          （{{ presenceFlips.map((f) => f.issue).join('、') }}）
        </template>
        <div class="ss-alert-body">
          不是判断变了，是模型这几轮漏写了 —— 这张表只能参考，
          别当成「他没提就是不在意」。
        </div>
      </el-alert>
      <el-alert v-else type="success" :closable="false" show-icon>
        <template #title>
          <b>{{ columns.length }} 条底线之间结论都一样</b>
        </template>
        <div class="ss-alert-body">
          「{{ result.party }}」这条底线怎么改，判断都没变 —— 相对稳，可以放心用。
        </div>
      </el-alert>

      <table class="ss-table">
        <thead>
          <tr>
            <th class="ss-issue" title="争点：双方谈不拢的具体事项">争点</th>
            <th class="ss-judge">判断</th>
            <th v-for="c in columns" :key="c.index" :title="c.value">
              {{ c.label }}<span v-if="c.dup" class="ss-dup">#{{ c.index + 1 }}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="it in result.issues" :key="it.issue"
              :class="{ chg: it.kind === '判断翻转' && it.changed, chg2: it.changed && it.kind !== '判断翻转' }">
            <td class="ss-issue">{{ it.issue }}</td>
            <td class="ss-judge">
              <span v-if="it.changed" class="ss-verdict"
                    :class="it.kind === '判断翻转' ? 'v-flip' : 'v-noise'">
                {{ it.kind === '判断翻转' ? '翻转' : '时有时无' }}
              </span>
              <span v-else class="ss-verdict v-stable">稳定</span>
            </td>
            <td v-for="(v, i) in it.sequence" :key="i"
                :title="ovTip(zopaOf(result.runs[i], it), v)">
              <span class="ss-ov" :class="ovClass(v)">{{ ovText(v) }}</span>
              <span v-if="v === '没有' && gapHint(zopaOf(result.runs[i], it))"
                    class="ss-gap">{{ gapHint(zopaOf(result.runs[i], it)) }}</span>
            </td>
          </tr>
          <tr v-if="!result.issues.length">
            <td :colspan="columns.length + 2" class="ss-empty">
              这几条底线跑下来都没有逐争点判定 —— 可能对话没谈开。换几条更贴近真实分歧的底线再试。
            </td>
          </tr>
        </tbody>
      </table>

      <div v-if="judgmentFlips.length" class="ss-flip-notes">
        <div v-for="(f, i) in judgmentFlips" :key="i" class="ss-flip-note">
          「{{ f.issue }}」{{ flipWhy(f) }}
        </div>
      </div>

      <div class="ss-legend">
        <span class="ss-ov ov-ok">能谈拢</span> 这个争点在这个底线写法下，两边能对上
        <span class="ss-ov ov-bad">谈不拢</span> 这个争点在这个底线写法下，两边对不上
        <span class="ss-ov ov-warn">要加条件</span> 光让 / 加没用 —— 得加别的东西才能谈成
        <span class="ss-ov ov-none">没谈到</span> 这一轮没碰这个争点 —— 不等于谈成了，也不等于谈崩了
      </div>

      <el-tabs v-model="detailTab" class="ss-detail">
        <el-tab-pane v-for="(r, i) in result.runs" :key="i"
                     :name="String(i)"
                     :label="`${columns[i]?.label || r.value}${r.ok ? '' : '（这条失败）'}`">
          <div v-if="!r.ok" class="ss-run-err">{{ r.error }}</div>
          <template v-else>
            <div class="ss-detail-line"><b>AI 建议怎么推</b>{{ r.next_move }}</div>
            <div v-if="r.unresolved?.length" class="ss-detail-line">
              <b>还没谈成</b>{{ r.unresolved.join('；') }}
            </div>
            <div class="ss-detail-line"><b>推荐方案</b>
              <ol class="ss-plan">
                <li v-for="c in r.plan" :key="c.clause_id">{{ c.text }}</li>
              </ol>
            </div>
            <div v-if="r.warnings?.length" class="ss-detail-line ss-run-err">
              {{ r.warnings.join('；') }}
            </div>
          </template>
        </el-tab-pane>
      </el-tabs>

      <div class="ss-foot">
        只跑前 {{ result.rounds }} 轮 + 一次推荐方案，发言温度 {{ result.temperature }}。
        结论按<b>方向</b>读（翻 / 不翻），别按单次数字读 ——
        模型随机性还在，同一条底线重跑也可能换个说法。
      </div>
    </template>

    <template #footer>
      <el-button v-if="result" :disabled="running" @click="result = null; resetDefaults()">
        再扫一次
      </el-button>
      <el-button @click="open = false">{{ running ? '后台继续跑' : '关闭' }}</el-button>
      <el-button v-if="!result" type="primary" :loading="running" :disabled="!canScan"
                 @click="scan">
        开始扫描（{{ unique.length }} 条）
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.ss-intro { font-size: 13px; line-height: 1.8; color: var(--text-2); margin-bottom: 12px; }
.ss-tagline {
  display: inline-block; margin-right: 6px; padding: 0 8px;
  font-size: 11px; line-height: 18px; color: var(--accent-fg);
  background: var(--accent-soft); border: 1px solid var(--accent-line);
  border-radius: 999px;
}
.ss-warn { color: var(--text-3); margin-left: 6px; }
.ss-form { border: 1px solid var(--border); border-radius: 10px; padding: 12px; background: var(--surface); }
.ss-row { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 10px; }
.ss-k { flex: 0 0 80px; font-size: 13px; color: var(--text-3); padding-top: 4px; }
.ss-hint { font-size: 12px; color: var(--text-3); line-height: 1.7; }
.ss-values { margin-bottom: 6px; }
.ss-inputs { flex: 1; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.ss-run { padding: 12px 4px 4px; }
.ss-run-text { font-size: 13px; color: var(--text-2); margin-bottom: 8px; }
.ss-table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 14px 0 6px; }
.ss-table th, .ss-table td {
  border: 1px solid var(--border); padding: 5px 8px;
  text-align: left; vertical-align: middle; white-space: nowrap;
}
.ss-table th { background: var(--surface); font-weight: 600; color: var(--text-2); }
.ss-table tr.chg td { background: #fff8f5; }
.ss-table tr.chg2 td { background: #fafafa; }
.ss-issue { width: 150px; font-weight: 600; white-space: normal; }
.ss-judge { width: 80px; }
.ss-verdict {
  display: inline-block; padding: 0 7px; border-radius: 999px;
  font-size: 10.5px; font-weight: 600; line-height: 18px;
}
.v-flip {
  background: var(--bad-soft); color: var(--bad-fg);
  /* 结果一出来先轻轻闪两下 —— 演示视频里这一帧是钩子 */
  animation: flip-pulse 900ms ease-out 2;
}
@keyframes flip-pulse {
  0% { box-shadow: 0 0 0 0 rgba(179, 53, 47, 0.35); }
  100% { box-shadow: 0 0 0 7px rgba(179, 53, 47, 0); }
}
.v-noise { background: #eef0f2; color: var(--verdict-noise); }
.v-stable { color: var(--verdict-stable); background: transparent; font-weight: 400; }
.ss-ov {
  display: inline-block; min-width: 34px; text-align: center;
  padding: 0 7px; border-radius: 999px; font-size: 11px; line-height: 18px;
  border: 1px solid transparent;
}
.ov-ok { background: var(--ok-soft); color: var(--ok-fg); border-color: var(--ok-line); }
.ov-warn { background: var(--warn-soft); color: var(--warn-fg); border-color: var(--warn-line); }
.ov-bad { background: var(--bad-soft); color: var(--bad-fg); border-color: var(--bad-line); }
.ov-none { background: transparent; color: var(--text-3); border-color: var(--border); }
.ss-flip-notes { margin: 2px 0 10px; }
.ss-flip-note { font-size: 12px; line-height: 1.75; color: var(--text-2); }
.ss-legend {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  font-size: 11px; color: var(--text-3); margin-bottom: 10px;
}
.ss-legend .ss-ov { margin-left: 8px; }
.ss-legend .ss-ov:first-child { margin-left: 0; }
.ss-gap { margin-left: 4px; font-size: 10.5px; color: var(--text-3); }
.ss-empty { color: var(--text-3); white-space: normal; }
.ss-dup { color: var(--text-3); font-weight: 400; margin-left: 2px; }
.ss-detail { margin-top: 2px; }
.ss-detail :deep(.el-tabs__header) { margin-bottom: 10px; }
.ss-detail :deep(.el-tabs__item) { font-size: 12px; height: 32px; }
.ss-detail-line { font-size: 12px; line-height: 1.8; color: var(--text-2); margin-bottom: 2px; }
.ss-detail-line b { color: var(--accent); margin-right: 6px; }
.ss-plan { margin: 2px 0; padding-left: 18px; }
.ss-run-err { color: var(--bad); font-size: 12px; line-height: 1.7; }
.ss-alert-body { font-size: 12.5px; line-height: 1.75; margin-top: 4px; }
.ss-flip-detail { margin-top: 6px; font-size: 12px; color: var(--text-2); }
.ss-flip-detail summary { cursor: pointer; color: var(--accent); }
.ss-flip-line { margin-top: 4px; line-height: 1.7; }
.ss-flip-where { color: var(--text-3); }
.ss-foot { margin-top: 10px; font-size: 11px; color: var(--text-3); line-height: 1.8; }
</style>
