<script setup>
import {
  computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch,
} from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { gapHint, overlapText } from '../overlap'
import { pollJob as pollJobStatus } from '../jobPoll'
import { LIFE_OPTIONS } from '../constants'
import NegotiationHistoryDialog from './NegotiationHistoryDialog.vue'
import RevisionDialog from './RevisionDialog.vue'
import ForkCompare from './ForkCompare.vue'
import SensitivityDialog from './SensitivityDialog.vue'

const props = defineProps({
  caseId: { type: String, required: true },
  clauses: { type: Array, required: true },
  /** 左侧当前选中的方案版本；草稿就是 null */
  planId: { type: String, default: null },
  /** 这个案子里已存的所有版本，起点的来源 */
  plans: { type: Array, default: () => [] },
  /** 左侧条款有没有未保存的改动 */
  planDirty: { type: Boolean, default: false },
  parties: { type: Array, default: () => [] },
})

const emit = defineEmits(['revised', 'pick-plan', 'ask-options', 'write-own',
  'started', 'reset', 'plan-saved', 'active', 'stage'])

const neg = ref(null)
const busy = ref(false)
const error = ref('')
const roundLimit = ref(6)
const snapshotOpen = ref(false)
const tail = ref(null)

const editDialog = ref(false)
const editForm = reactive({
  role: '', name: '', position: '', bottom_line: '', notes: '', life_situation: [],
})

// 方案调整
const revising = ref('')          // 正在调的方向，空表示没在调
const revision = ref(null)
const revisionOpen = ref(false)

// 分叉实验（P5）
const forkCompareOpen = ref(false)
const forkSource = ref(null)

// 敏感度扫描（P6）
const sensitivityOpen = ref(false)
const sensitivity = computed(() => neg.value?.sensitivity || null)
/**
 * 正在跑的扫描（本标签页刚启动的，或服务端登记的）。
 *
 * ⚠️ 扫描占着唯一的队列 worker；不挡住「下一轮 / 出推荐方案」的话，
 *    任务会排在扫描后面，`pollJob` 120 秒后误报「这一轮等太久了」。
 */
const scanJobId = ref('')
const scanning = computed(() =>
  !!scanJobId.value || !!neg.value?.sensitivity_job_id)
const flipCount = computed(() => {
  const s = sensitivity.value
  if (!s) return 0
  if (Array.isArray(s.judgment_flips)) return s.judgment_flips.length
  // 老结果没有 judgment_flips：按「两边都有判断」筛一遍
  return (s.flips || []).filter((f) => f.from && f.to).length
})
const presenceCount = computed(() => {
  const s = sensitivity.value
  if (!s) return 0
  if (Array.isArray(s.presence_flips)) return s.presence_flips.length
  return (s.flips || []).filter((f) => !(f.from && f.to)).length
})

/** 扫描开始：先本地记住，别等 Java 把 job_id 写回来才挡住其它按钮。 */
function onScanStarted(id) {
  scanJobId.value = id || ''
}

/** 扫描跑完：结果已经由 Java 落库，把这一场的新状态换进来。 */
function onSensitivityUpdated(next) {
  scanJobId.value = ''
  if (next?.neg_id === neg.value?.neg_id) neg.value = next
}

/** 扫描失败 / 过期：清掉本地标记，并以服务端为准重新拉一次。 */
async function onScanFailed() {
  scanJobId.value = ''
  if (!neg.value) return
  try {
    neg.value = await api.getNegotiation(neg.value.neg_id)
  } catch {
    /* 刷新失败就等下一次轮询；按钮先放开 */
  }
}

/**
 * 动手前先跟服务端对一次扫描状态。
 *
 * ⚠️ 另一个标签页刚启动扫描时，本页的 `neg` 还是旧的；不拉这一次，
 *    「下一轮 / 出推荐方案」就会排到扫描后面（只有一个 worker，会干等）。
 *    拉不到就按本地状态走，真排队了 pollJob 还有超时提示兜底。
 */
async function syncScanState() {
  if (!neg.value) return
  try {
    const fresh = await api.getNegotiation(neg.value.neg_id)
    if (fresh?.neg_id !== neg.value.neg_id) return
    // 只同步扫描锁，不整份覆盖：本页的对话状态可能比这趟 GET 新
    neg.value = { ...neg.value, sensitivity_job_id: fresh.sensitivity_job_id || '' }
  } catch {
    /* 网络抖动不拦人 */
  }
}

// 进度广播（P4）：另一个标签页 / 关掉再回来，也能看到「谁正在说」
const background = ref(null)
let progressTimer = null
let polling = false

const tailOf = (s) => {
  const text = String(s || '')
  return text.length > 60 ? '…' + text.slice(-60) : text
}

async function pollProgress() {
  if (polling) return                    // 上一次还没回来，别叠请求
  if (!neg.value) {
    background.value = null
    return
  }
  // 本机正在跑（有流式气泡）时不看广播 —— 那是别人的进度
  if (busy.value || streaming.value) {
    background.value = null
    return
  }
  polling = true
  try {
    const p = await api.negotiationProgress(neg.value.neg_id)
    if (p.active || p.status === 'error') {
      background.value = p
      // 停在越界让步上：把 pending 卡片拉下来（只拉一次，pending 到了就不再拉）
      if (p.status === 'interrupted' && !pending.value) {
        neg.value = await api.getNegotiation(neg.value.neg_id)
      }
    } else if (background.value) {
      // 刚跑完：这一场已经落库，刷新
      background.value = null
      neg.value = await api.getNegotiation(neg.value.neg_id)
      ElMessage.success('上一轮已经跑完，已刷新')
    }
  } catch {
    /* 进度是加分项，失败不打扰 */
  } finally {
    polling = false
  }
}

function startProgressPoll() {
  stopProgressPoll()
  progressTimer = setInterval(pollProgress, 1500)
  pollProgress()
}

function stopProgressPoll() {
  if (progressTimer) {
    clearInterval(progressTimer)
    progressTimer = null
  }
}

// 历次推演
const historyOpen = ref(false)
const historyCount = ref(0)
/** 看的是历史记录（不是刚开的那一场）—— 只影响提示文案，不影响能不能接着跑 */
const historyView = ref(false)

/**
 * 正在生成中的那一句。`speech` 是**目前为止的整句话**，不是增量。
 *
 * ⚠️ 这里的内容**没经过任何校验** —— 格式、让步核对、底线冲突都要等流结束后
 * 才做。所以它只出现在「正在说」的气泡里，不能拿去算任何东西。
 */
const streaming = ref(null)

// ── 流式打字机 ─────────────────────────────────────────────
// pollJob 每 200ms 才带回一段字；如果直接替换 speech，气泡会「一段一段蹦」。
// 这里把收到的整句放进 target，再按固定节奏一个字一个字吐出来，
// 积压多时自动加速（只影响观感，不影响任何判定）。
// 16ms ≈ 60 字/秒：正常屏幕上一帧一个字，看起来是连续的。
// 模型一批可能吐 20–50 字，积压多时每帧多吐两个字追上。
const TYPE_BASE_MS = 16
let typeTimer = null

function typeStep() {
  const s = streaming.value
  if (!s) return
  const target = s.target || ''
  if (s.speech.length >= target.length) return
  const backlog = target.length - s.speech.length
  const n = backlog > 48 ? 3 : backlog > 16 ? 2 : 1
  s.speech = target.slice(0, s.speech.length + n)
}

function startTypewriter() {
  if (typeTimer) return
  typeTimer = setInterval(typeStep, TYPE_BASE_MS)
}

function stopTypewriter() {
  if (typeTimer) clearInterval(typeTimer)
  typeTimer = null
}

/** 任务结束时把剩下的字尽快吐完，别让最后几个字一闪而过或直接消失 */
async function finishTypewriter() {
  // 最多再追 2 秒：模型一次吐 30–50 字时，最后一截也不能直接闪过去
  for (let i = 0; i < 100; i++) {
    if (!streaming.value) return
    if (streaming.value.speech.length >= (streaming.value.target || '').length) return
    typeStep()
    await new Promise((r) => setTimeout(r, 20))
  }
}

const turns = computed(() => neg.value?.turns || [])
const personas = computed(() => neg.value?.personas || {})
const roleKeys = computed(() => Object.keys(personas.value))
const rec = computed(() => neg.value?.recommendation || null)
const done = computed(() => neg.value?.status === 'done')

// 工作台顶部的三步进度：没开推演 / 正在谈 / 已出推荐方案
watch(
  [() => neg.value?.neg_id, () => !!rec.value],
  () => emit('stage', !neg.value ? 'plan' : rec.value ? 'done' : 'neg'),
  { immediate: true },
)
/** 一句被「越界让步」拦下来的发言，等调解员决定（P2） */
const pending = computed(() => neg.value?.pending || null)

/** 一轮 = 每个当事人各说一句。所以"说完几句"和"说完几轮"要分开算。 */
const partyCount = computed(() =>
  neg.value?.party_count || roleKeys.value.length || 2)
const roundsDone = computed(() =>
  Math.floor(turns.value.length / partyCount.value))
const canStep = computed(() =>
  !!neg.value && !done.value && !pending.value && !scanning.value &&
  roundsDone.value < neg.value.max_rounds)
const remainingRounds = computed(() => {
  if (!neg.value) return 0
  return Math.max(0, neg.value.max_rounds - roundsDone.value)
})
/** 一句约 7–10 秒，一轮两句；按 20 秒/轮估，宁可说多不说少 */
const etaText = computed(() =>
  remainingRounds.value ? `约还需 ${remainingRounds.value * 20} 秒` : '')

// ── 起点：进来先定谈哪一份方案 ──────────────────────────────────────

const startPlan = computed(() =>
  props.plans.find((p) => p.plan_id === props.planId) || null)

const hasStart = computed(() => !!startPlan.value || props.clauses.length > 0)

/** 起点叫什么。存过的用版本号，没存的就叫草稿 —— 和 Java 那边算出来的口径一致。 */
const startLabel = computed(() => {
  if (!startPlan.value) return props.clauses.length ? '草稿（未存版本）' : ''
  const v = `v${startPlan.value.version}`
  return props.planDirty ? `${v}（含未保存修改）` : v
})

const snapshotPlan = computed(() => neg.value?.plan || [])
// 老记录（加 plan_label 之前建的）没有这个字段，不能瞎猜成「手写方案」
const snapshotLabel = computed(() => neg.value?.plan_label || '未记录版本')

/** 甲方在左，乙方在右 —— 顺序按人设对象的键顺序，固定不变 */
const isLeft = (speaker) => roleKeys.value[0] === speaker
const nameOf = (role) => personas.value[role]?.name || role
const initial = (role) => (nameOf(role) || role).trim().charAt(0) || role.charAt(0)

const nextSpeaker = computed(() => {
  const keys = roleKeys.value
  if (!keys.length) return ''
  const role = keys[turns.value.length % keys.length]
  return personas.value[role]?.name || role
})

/**
 * 左侧改了方案，但本场推演谈的还是旧的那份 —— 必须说出来。
 *
 * 这正是用户提的那个 bug：有四个版本，却不知道对话在谈哪一版。
 * 光显示版本号还不够，「切了版本/改了条款但没重开」才是最迷惑的情况。
 */
const drift = computed(() => {
  // busy 期间正在存版本 / 开新场，左右暂时对不上是正常的，别闪提示
  if (!neg.value || historyView.value || busy.value) return ''
  const label = snapshotLabel.value
  if ((neg.value.plan_id || null) !== (props.planId || null)) {
    return `左边已经切到别的方案版本了，本场推演谈的仍是「${label}」。要谈新版请点「重来」再开一场。`
  }
  if (sig(neg.value.plan) !== sig(props.clauses)) {
    return `左边的条款改过了，本场推演谈的仍是「${label}」。改动要生效请点「重来」再开一场。`
  }
  return ''
})

function sig(list) {
  return JSON.stringify((list || []).map((c) => [String(c.clause_id), (c.text || '').trim()]))
}

/**
 * 这一轮有没有「让步」可显示。
 *
 * ⚠️ 优先看代码判的 `concession_source`：模型常把「没让」写成
 * 「无（只是承认了对方的好意，但未做实质性让步）」这种长句，
 * 光比字符串 `=== '无'` 会把它当成让步显示出来。
 * 老记录没有这个字段，退回原来的判断。
 */
const hasConcession = (t) => {
  if (t.concession_source) return t.concession_source !== '没让'
  return !!t.conceded && t.conceded !== '无'
}

const hasInner = (t) => !!t.probing || hasConcession(t) ||
  (!!t.acceptable_if && t.acceptable_if !== '还不能')

/**
 * 开一场推演。
 *
 * `clauses` / `planId` 可以显式传 —— 方案调整完要立刻用**新版**开下一场，
 * 那时候 props 还没刷新，不能读 props。
 */
async function start(clauses = props.clauses, planId = props.planId) {
  const plan = clauses.map((c) => ({ clause_id: c.clause_id, text: c.text }))
  if (!plan.length || !plan[0].text.trim()) {
    error.value = '方案还是空的，先点「自动生成」或「手动生成」'
    return
  }
  busy.value = true
  error.value = ''
  try {
    // ── 开跑之前先把这一版存下来 ──────────────────────────────────
    // 调解员的原话：「你点了开始沙盘推演这一版自动保存，不需要草稿这个东西了」。
    // 所以「存为版本」按钮没了，改成在这里存 —— 只存真正被拿去谈的那一版，
    // 免得版本列表里堆一堆没跑过的草稿。
    if (props.planDirty || !planId) {
      const saved = await api.createPlan(props.caseId, plan, '')
      emit('plan-saved', saved)
      planId = saved.plan_id
    }
    const created = await api.createNegotiation(props.caseId, plan, roundLimit.value, planId)
    neg.value = created
    emit('started')
    // 人设写得太模糊时提醒一句。**规则在后端**（ai/app/persona_check.py），
    // 前端只负责显示 —— 别在这里加判断。
    for (const h of created.persona_hints || []) {
      ElMessage({ message: h.message, type: 'warning', duration: 9000, showClose: true })
    }
    snapshotOpen.value = false
    historyView.value = false
    refreshHistory()
    // ── 开跑就直接跑第一轮 ────────────────────────────────────────
    // 原来点了「开始沙盘推演」还要再点一次「下一轮」才能看到第一句话 ——
    // 多这一下没有任何信息量（2026-11-22 用户指出）。
    busy.value = false
    await step()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

// ── 历次推演 ────────────────────────────────────────────────────────

async function refreshHistory() {
  try {
    const res = await api.listNegotiations(props.caseId)
    historyCount.value = (res.negotiations || []).length
  } catch {
    /* 数不出来不影响用 */
  }
}

/**
 * 打开一场历史推演。
 *
 * ⚠️ 这不是只读的：如果那一场没跑完，接着跑、改人设都作用在它上面 ——
 * 那是合理的（「上次跑到一半，接着来」）。只有漂移提示会被压掉，
 * 因为那说的是「左边的方案变了」，跟历史记录没关系。
 */
async function openHistory(item) {
  busy.value = true
  try {
    neg.value = await api.getNegotiation(item.neg_id)
    historyView.value = true
    snapshotOpen.value = false
    revision.value = null
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  refreshHistory()
  startProgressPoll()
})
onBeforeUnmount(stopProgressPoll)

// 打开另一场 / 从历史切过来时，立刻看一次进度，并告诉外面「现在看的是哪一场」——
// 助手的上下文要靠它区分「本轮方案」和「推荐方案」
watch(() => neg.value?.neg_id, (id) => {
  emit('active', id || '')
  background.value = null
  pollProgress()
})

/**
 * 轮询一个后台任务，直到 done / interrupted。
 *
 * ⚠️ 任务在 **Python worker** 里跑，和 Java 的 HTTP 请求无关 ——
 * Java 中途重启，worker 照样跑完，结果在 Redis 里等下一次轮询。
 */
async function pollJob(jobId, onProgress, opts = {}) {
  const st = await pollJobStatus(jobId, {
    intervalMs: 600,
    timeoutMs: 120000,          // 一句约 7–15 秒；2 分钟足够覆盖一次排队
    ...opts,
    onStatus: (s) => { if (s.progress && onProgress) onProgress(s.progress) },
    errorText: '这一轮 AI 没答上来（不是你的问题）',
    timeoutText: '这一轮等太久了，刷新页面看看（任务可能还在跑）',
  })
  if (!st?.negotiation) throw new Error('任务完成了，但没拿到最新状态')
  return st.negotiation
}

/**
 * 跑**一轮**：双方各说一句。
 *
 * ⚠️ 一轮两句，一次任务一句 —— 这样第一个人说完就能显示出来，
 * 不用两个人一起憋十几秒。中途失败就停在半轮，下一轮会从断的地方接着补。
 */
async function step() {
  if (!neg.value || scanning.value) return
  busy.value = true
  error.value = ''
  try {
    const need = partyCount.value - (turns.value.length % partyCount.value)
    for (let i = 0; i < need; i++) {
      // 每句之前都对一次：一轮两句，另一页可能在中间启动扫描
      await syncScanState()
      if (scanning.value) {
        ElMessage.info('另一个标签页正在跑敏感度扫描，等它跑完再接着谈')
        return
      }
      const before = turns.value.length
      // 先说这句话的是谁 —— 一轮里两人各一句，按已说句数取模
      const speaker = roleKeys.value[turns.value.length % partyCount.value]
      streaming.value = { speaker, speech: '', target: '', gotProgress: false }
      startTypewriter()
      const { job_id } = await api.startStepJob(neg.value.neg_id)
      const next = await pollJob(job_id, (p) => {
        if (!streaming.value) return
        if (p.speaker) streaming.value.speaker = p.speaker
        if (p.speech) {
          streaming.value.target = p.speech
          streaming.value.gotProgress = true
        }
      }, { intervalMs: 200 })
      // 进度节流可能漏掉最后一小段：以落库的整句为准，别让最后几个字直接跳出来。
      // 如果整段都没收到进度（任务太快 / 测试桩），就直接显示，不做动画。
      if (streaming.value && next.turns?.length > before) {
        const spoken = next.turns[next.turns.length - 1]?.speech
        if (spoken) {
          streaming.value.target = spoken
          if (!streaming.value.gotProgress) streaming.value.speech = spoken
        }
      }
      await finishTypewriter()
      streaming.value = null
      neg.value = next
      if (next.warning) ElMessage.warning(next.warning)
      // 让步核对的结果（如「与底线冲突」）—— 调解员必须看见，不能只有分析层知道
      for (const w of next.warnings || []) {
        ElMessage({ message: w, type: 'warning', duration: 7000 })
      }
      // 越界让步被拦下了：这一句还没落库，等调解员决定，别接着跑下一个人
      if (next.pending) break
      if (turns.value.length <= before) break   // 没产出就别继续打，否则会把一次失败刷成两条
    }
  } catch (e) {
    error.value = e.message
  } finally {
    stopTypewriter()
    streaming.value = null
    busy.value = false
  }
  // 跑到轮数上限了就直接出推荐方案 —— 那本来就是下一步，没必要再点一下
  await autoFinishIfExhausted()
}

/**
 * 处理一句被拦下来的越界让步。
 *
 * accept：接受风险 —— 这一句落进对话，推荐方案里永久带 ⚠️。
 * retry：重跑 —— 同一方带着「不许再让 X」的约束再说一次。
 *
 * ⚠️ 决定完之后如果这一轮还差人没说完，接着把这一轮补完 ——
 * 和「下一轮 = 双方各一句」的口径一致，不然会停在半轮。
 */
async function resume(decision) {
  if (!neg.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const next = await api.resumeNegotiation(neg.value.neg_id, decision)
    neg.value = next
    for (const w of next.warnings || []) {
      ElMessage({ message: w, type: 'warning', duration: 7000 })
    }
    if (decision === 'accept') {
      ElMessage({
        message: '已记下：方案里会标「需当面核实」',
        type: 'warning', duration: 7000,
      })
    }
    busy.value = false
    if (next.pending) return          // 重跑出来还是越界，卡片换成新的一句
    if (turns.value.length % partyCount.value !== 0) {
      await step()                    // 半轮：把这一轮补完
    } else {
      await autoFinishIfExhausted()
    }
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

/**
 * 打开分叉对比：里面有「新建分叉」，也能看已经分过的两支。
 *
 * ⚠️ 从一支分叉记录上点，要找的是它的**父场** —— 分叉是相对父场说的，
 * 拿子场去看只会看到空。
 */
async function openForkCompare() {
  if (!neg.value) return
  let src = neg.value
  if (src.parent_neg_id) {
    try {
      src = await api.getNegotiation(src.parent_neg_id)
    } catch (e) {
      ElMessage.error(e.message)
      return
    }
  }
  forkSource.value = src
  forkCompareOpen.value = true
}

/**
 * 连跑 n 轮。
 *
 * ⚠️ 为什么要有这个：2026-11-19 用户的原话是「点一下等一会、再点一下再等一会，
 * 卡点太多」。一次等 6–9 秒是模型决定的，改不了；
 * **但每轮都要点一下是界面决定的，改得了。**
 *
 * 中途哪一轮没产出就停 —— 不能把一次失败刷成后面几轮的空转。
 */
async function stepMany(n) {
  for (let i = 0; i < n; i++) {
    if (!canStep.value) break
    await step()
    if (done.value) break
  }
}

/** 轮数用完了就自动出推荐方案。失败不打扰（finish 自己会写 error）。 */
async function autoFinishIfExhausted() {
  if (!neg.value || done.value) return
  if (roundsDone.value < neg.value.max_rounds) return
  await finish()
}

async function finish() {
  if (!neg.value || scanning.value) return
  busy.value = true
  error.value = ''
  try {
    await syncScanState()
    if (scanning.value) {
      ElMessage.info('另一个标签页正在跑敏感度扫描，等它跑完再出推荐方案')
      return
    }
    const { job_id } = await api.startFinishJob(neg.value.neg_id)
    neg.value = await pollJob(job_id)
    refreshHistory()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

function fillForm(role) {
  const p = personas.value[role]
  if (!p) return
  Object.assign(editForm, {
    role, name: p.name, position: p.position || '',
    bottom_line: p.bottom_line || '', notes: p.notes || '',
    life_situation: [...(p.life_situation || [])],
  })
}

function openEdit(role) {
  if (!role) return
  if (pending.value) {
    // 改写人设会让「重跑」用哪一版底线变得说不清，先处理完这一句
    ElMessage.warning('先处理完这一句越界让步，再改角色设定')
    return
  }
  fillForm(role)
  editDialog.value = true
}

async function saveEdit() {
  busy.value = true
  try {
    neg.value = await api.updatePersona(neg.value.neg_id, {
      role: editForm.role,
      position: editForm.position,
      bottom_line: editForm.bottom_line,
      notes: editForm.notes,
      life_situation: editForm.life_situation,
    })
    editDialog.value = false
    ElMessage.success('角色设定已更新，下一轮生效')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    busy.value = false
  }
}

/**
 * 看完推演，把方案往某个方向调。
 *
 * ⚠️ 服务端会**直接存成一个新版本** —— 这里不设「保存」按钮。
 *    存完通知外面刷新方案列表并切到新版，全靠它自己。
 */
/**
 * 看完推演调方案。
 *
 * ⚠️ 2026-11-24 用户反馈：「出完推荐方案后跑下一轮是三个选项，可好像和推荐方案无关了」。
 * 对 —— 原来三个方向都是拿**本场那版**做基准，推荐方案白出了。
 * 现在默认以**推荐方案**为基准：`base = 'recommendation'`。
 */
async function revise(lean, base = 'recommendation') {
  if (!neg.value || revising.value) return
  revising.value = lean
  error.value = ''
  try {
    const res = await api.revisePlan(neg.value.neg_id, lean, '', base)
    revision.value = res
    revisionOpen.value = true
    if (!res.plan) return

    // 左边先切到新版本（血缘要对上）
    emit('revised', res.plan)
    // ⚠️ 2026-11-24：**不在这里开下一场**。
    // 原来这里 start() + step()，而 start() 自己也会跑第一轮 ——
    // 用户看到的是「弹窗还没关，下一场已经连跑两轮了」。
    // 等他在弹窗里点「用这版开始推演」，再开始（start 自动跑一轮）。
  } catch (e) {
    error.value = e.message
  } finally {
    revising.value = ''
  }
}

/** 三类问题用三种颜色：会被打回 / 写了也没用 / 要先确认 */
/** 推荐方案原样拿来开下一场 —— 不调模型，直接 start */
async function useRecommendation() {
  if (!rec.value?.plan?.length) return
  await start(rec.value.plan.map((c) => ({ clause_id: c.clause_id, text: c.text })), null)
}

/** 弹窗里确认了（可能改过条款）：这时才开下一场，start 会自动跑第一轮 */
async function onRevisionConfirm({ clauses, planId }) {
  await start(clauses, planId)
}

/** 四类问题四种颜色 —— 维度是「谁在拒绝」 */
const kindCls = (k) =>
  k === '会被打回' ? 'kind-reject'
    : k === '写了也没用' ? 'kind-useless'
      : k === '法律表述瑕疵' ? 'kind-flaw' : 'kind-confirm'
// 数据里仍是四类的规范名；界面上换成调解员一眼懂的说法
const KIND_TEXT = {
  会被打回: '对方会拒',
  写了也没用: '写了不顶用',
  要先确认: '得先问清楚',
  法律表述瑕疵: '措辞不严谨',
}
const kindText = (k) => KIND_TEXT[k] || k

/** 自己改：把现在的方案抄进方案桌，退回到可编辑状态。 */
function writeOwn() {
  emit('write-own', neg.value ? neg.value.plan : null)
  reset()
}

/** 起点选择里的「手动生成」：清空方案桌，自己敲几条。 */
function writeBlank() {
  emit('write-own', null)
}

function reset() {
  neg.value = null
  error.value = ''
  snapshotOpen.value = false
  revision.value = null
  historyView.value = false
  // 回到起点选择 = 方案重新可改（编辑态由工作台管）
  emit('reset')
}

// 新的一轮说完，滚到最新那条
// （jsdom 没有 scrollIntoView，加问号跳过，冒烟测试才不会被这条打断）
watch(() => turns.value.length, async () => {
  await nextTick()
  tail.value?.scrollIntoView?.({ behavior: 'smooth', block: 'end' })
})

// 流式说话时气泡在长高，也要跟着滚 —— 否则用户盯着半句话发呆，看不到后面的字。
// 用 'auto' 而不是 'smooth'：每来一片就触发一次 smooth，页面会一直处于滚动动画里。
// 打字机每 70ms 吐一次字，滚动节流到 100ms，别让布局每帧都重算。
let lastStreamScroll = 0
watch(() => streaming.value?.speech, async () => {
  const now = Date.now()
  if (now - lastStreamScroll < 100) return
  lastStreamScroll = now
  await nextTick()
  tail.value?.scrollIntoView?.({ block: 'end' })
})
</script>

<template>
  <div class="neg">
    <!-- 控制条 -->
    <div class="neg-bar">
      <template v-if="!neg">
        <span class="hint">轮数</span>
        <el-input-number v-model="roundLimit" :min="2" :max="12" size="small" style="width: 96px" />
        <span class="hint">（一轮 = 双方各说一句）</span>
        <div class="spacer" />
        <el-button v-if="historyCount" size="small" @click="historyOpen = true">
          历次推演（{{ historyCount }}）
        </el-button>
        <el-button type="primary" :loading="busy" :disabled="!hasStart" @click="start()">
          开始沙盘推演
        </el-button>
      </template>
      <template v-else>
        <span class="hint">
          第 {{ roundsDone }} / {{ neg.max_rounds }} 轮
          <template v-if="etaText">· {{ etaText }}</template>
        </span>
        <el-button type="primary" :loading="busy" :disabled="!canStep" @click="step">
          下一轮（双方各一句）
        </el-button>
        <el-button :loading="busy" :disabled="!canStep"
                   @click="stepMany(remainingRounds)">
          跑完剩余
        </el-button>
        <el-button :loading="busy" :disabled="!turns.length || done || !!pending || scanning" @click="finish">
          出推荐方案
        </el-button>
        <!-- 对话一滚，人设卡就跑上去了；而这个按钮正是「每轮之间」最常用的 -->
        <el-button size="small" :disabled="busy" @click="openEdit(roleKeys[0])">改角色设定</el-button>
        <!-- P5：同一条历史分两支，只改一个人设 -->
        <el-button size="small" :disabled="busy || !turns.length || !!pending"
                   title="从当前对话分出去，改一个人的立场或底线，看另一条路怎么走"
                   @click="openForkCompare">分叉实验</el-button>
        <!-- P6：只改一条底线，跑 N 条，看结论在哪翻 -->
        <el-button size="small" :disabled="busy || !!pending"
                   title="只改一条底线跑几条短推演，测结论稳不稳"
                   @click="sensitivityOpen = true">敏感度扫描</el-button>
        <div class="spacer" />
        <el-button v-if="historyCount" size="small" :disabled="busy" @click="historyOpen = true">
          历次推演（{{ historyCount }}）
        </el-button>
        <el-button size="small" :disabled="busy" @click="reset">重来</el-button>
      </template>
    </div>

    <!-- 敏感度扫描（P6）：结果或正在跑的任务 —— 点一下回到那张表 -->
    <div v-if="neg && (sensitivity || scanning)" class="sens-line"
         @click="sensitivityOpen = true">
      <template v-if="scanning">
        敏感度扫描正在跑（约 1–2 分钟），点开看进度
      </template>
      <template v-else>
        敏感度扫描（{{ sensitivity.party }} · {{ sensitivity.values?.length || 0 }} 条底线）：
        <b v-if="flipCount">{{ flipCount }} 个争点随底线翻转</b>
        <b v-else-if="presenceCount">结论没有翻转（{{ presenceCount }} 个争点时有时无）</b>
        <b v-else>结论没有翻转</b>
        <span class="sens-view">查看</span>
      </template>
    </div>

    <el-alert v-if="historyView && neg" type="info" :closable="false" show-icon
              style="margin: 0 14px 10px">
      <template #title>
        正在看历史记录「{{ snapshotLabel }}」（第 {{ roundsDone }} / {{ neg.max_rounds }} 轮）。
        接着跑、改角色设定都会作用在<b>这一场</b>上。
      </template>
    </el-alert>

    <!-- ⭐ 起点：进来先定谈哪一份方案。
         不这样的话，用户一进来就被默认用了某个版本，顶部冒出「基于 v1」会很莫名。 -->
    <div v-if="!neg" class="start">
      <div class="start-hd">
        <template v-if="hasStart">本次推演围绕这份方案</template>
        <template v-else>先定这次要谈的方案</template>
      </div>

      <div v-if="hasStart" class="start-chosen">
        <span class="snap-label">{{ startLabel }}</span>
        <span class="snap-n">{{ clauses.length }} 条</span>
        <ol class="start-clauses">
          <li v-for="c in clauses" :key="c.clause_id">{{ c.text || '（空条款）' }}</li>
        </ol>
      </div>
      <div v-else class="hint" style="margin-bottom: 10px">
        沙盘推演是围绕<b>一份具体的方案</b>进行的。先选好谈哪一份，再开演：
      </div>

      <div class="start-ways">
        <el-button size="small" @click="emit('ask-options')">自动生成</el-button>
        <el-button size="small" @click="writeBlank">手动生成</el-button>
      </div>

      <template v-if="plans.length">
        <div class="start-sub">或者用已经存过的版本：</div>
        <div class="vers">
          <div v-for="p in plans" :key="p.plan_id" class="ver"
               :class="{ on: p.plan_id === planId }"
               @click="emit('pick-plan', p)">
            <span class="ver-no">v{{ p.version }}</span>
            <span v-if="p.note" class="ver-note">{{ p.note }}</span>
            <span class="ver-n">{{ p.clauses.length }} 条</span>
          </div>
        </div>
      </template>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon
              style="margin: 0 14px 10px" />

    <!-- ⭐ 本次推演基于哪一版方案 —— 这个不显示，用户就不知道在谈哪版 -->
    <div v-if="neg" class="snap">
      <div class="snap-hd" @click="snapshotOpen = !snapshotOpen">
        <span class="snap-k">本次推演用的是</span>
        <span class="snap-label">{{ snapshotLabel }}</span>
        <span class="snap-n">{{ snapshotPlan.length }} 条</span>
        <span class="snap-toggle">{{ snapshotOpen ? '收起 ▴' : '展开条款 ▾' }}</span>
      </div>
      <ol v-if="snapshotOpen" class="snap-list">
        <li v-for="c in snapshotPlan" :key="c.clause_id">{{ c.text }}</li>
      </ol>
    </div>

    <el-alert v-if="drift" :title="drift" type="warning" :closable="false" show-icon
              style="margin: 0 14px 10px" />

    <!-- 进度广播（P4）：另一个标签页 / 关掉再回来时，这一步还在跑 -->
    <el-alert v-if="background && !pending" type="info" :closable="false" show-icon
              style="margin: 0 14px 10px">
      <template #title>
        <template v-if="background.stage === 'analyst'">
          分析师正在读整场对话，出推荐方案…
        </template>
        <template v-else-if="background.status === 'error'">
          上一轮失败了：{{ background.message }}
        </template>
        <template v-else>
          {{ background.speaker || '模型' }} 正在说…
          <span v-if="background.round">（第 {{ background.round }} 轮）</span>
          <span v-if="background.speech" class="bg-speech">
            「{{ tailOf(background.speech) }}」
          </span>
        </template>
      </template>
    </el-alert>

    <!-- 人设：固定在顶上一条。完整立场左边「当事人」面板里已经有了，
         这里只留「谁在谈、底线在哪」—— 对话滚起来也不会看不见 -->
    <div v-if="neg" class="personas">
      <div v-for="role in roleKeys" :key="role" class="persona" @click="openEdit(role)">
        <span class="avatar sm" :class="isLeft(role) ? 'av-a' : 'av-b'">{{ initial(role) }}</span>
        <span class="p-name">{{ nameOf(role) }}</span>
        <span class="p-role">{{ role }}</span>
        <span class="p-bottom"><b>底线</b>{{ personas[role].bottom_line }}</span>
        <span class="p-edit">改</span>
      </div>
    </div>

    <!-- ⚠️ 下面这块是滚动区：上面几条（控制条 / 方案版本 / 人设）必须固定 -->
    <div class="neg-scroll">
      <!-- ── 对话（QQ 样式：头像 + 左右分列 + 气泡尾巴）── -->
      <div v-if="neg" class="chat">
        <!-- 已经有「正在说」的气泡时就别再说「还没开始」—— 两句话同时出现，
             用户会以为系统卡住了 -->
        <div v-if="!turns.length && !streaming && !background" class="empty"
             style="padding: 44px 20px">
          还没开始。
        </div>

        <template v-for="(t, i) in turns" :key="i">
          <!-- 一轮里两个人各说一句，所以轮次标在**开头**，不挂在每条上 -->
          <div v-if="i === 0 || t.round_no !== turns[i - 1].round_no" class="round-div">
            <span>第 {{ t.round_no }} 轮</span>
          </div>

          <div class="msg" :class="isLeft(t.speaker) ? 'msg-l' : 'msg-r'">
          <div class="avatar" :class="isLeft(t.speaker) ? 'av-a' : 'av-b'">{{ initial(t.speaker) }}</div>

          <div class="msg-main">
            <div class="msg-hd">
              <span class="msg-name">{{ nameOf(t.speaker) }}</span>
              <span class="msg-role">{{ t.speaker }}</span>
            </div>

            <div class="bubble">{{ t.speech }}</div>

            <!-- 内部状态：给调解员看的，不是当事人说的话，视觉上必须分开 -->
            <div v-if="hasInner(t)" class="inner">
              <!-- 「仅你可见」和「主动给的」都删掉了（2026-11-22 用户要求）：
                   虚线框本身已经说明它不是当事人说的话，再挂个标签反而像在解释自己。 -->
              <span v-if="hasConcession(t)" class="inner-i">
                <b>本轮退让</b>{{ t.conceded }}
                <!-- 让步的可信度：与底线冲突的不能当对方真实边界用。
                     「换来的」保留 —— 它区分的是「真让了」和「假让了」，
                     这是这一块唯一有判断价值的信息。 -->
                <em v-if="t.concession_risk" class="src src-bad"
                    title="这句让步别当他真实的边界用">
                  ⚠️ 超出他说的底线（他说过：{{ t.concession_risk }} 绝不让）
                </em>
                <em v-else-if="t.concession_source === '换来的'" class="src src-ok"
                    title="对方上一句给了具体条件，这条让步是换来的，可以当边界用">
                  有对价
                </em>
              </span>
              <span v-if="t.acceptable_if && t.acceptable_if !== '还不能'" class="inner-i">
                <b>松口条件</b>{{ t.acceptable_if }}
              </span>
              <span v-if="t.probing" class="inner-i"><b>试探对方</b>{{ t.probing }}</span>
            </div>
          </div>
          </div>
        </template>

        <!-- ⭐ 越界让步：这一句被拦下来了，**还没进 turns**。
             必须先决定，才能接着跑 —— 「接受风险」之后推荐方案里永久带 ⚠️。 -->
        <div v-if="pending" class="pending-wrap">
          <div class="msg" :class="isLeft(pending.speaker) ? 'msg-l' : 'msg-r'">
            <div class="avatar" :class="isLeft(pending.speaker) ? 'av-a' : 'av-b'">
              {{ initial(pending.speaker) }}
            </div>
            <div class="msg-main">
              <div class="msg-hd">
                <span class="msg-name">{{ nameOf(pending.speaker) }}</span>
                <span class="msg-role">{{ pending.speaker }}</span>
                <span class="msg-pending">待你决定</span>
              </div>
              <div class="bubble bubble-pending">{{ pending.turn.speech }}</div>
            </div>
          </div>

          <div class="pending-card">
            <div class="pending-hd">⚠️ 这句话许得过头了，等你确认</div>
            <div class="pending-body">
              {{ nameOf(pending.speaker) }} 说了要让「<b>{{ pending.conceded }}</b>」，
              但他之前说过「<b>{{ pending.topic }}</b> 这事绝不让」。
              AI 可能把他写松了 —— 这句还没记进对话，你先定。
            </div>
            <div v-if="pending.retries === 1" class="pending-hint">
              这是最后一次重说：如果还越界，系统会直接换成一句守住底线的话，不再问你。
            </div>
            <div v-if="pending.can_retry === false" class="pending-hint">
              已经让他重说两次，还是越界 —— 这句只能就这样用；
              不想接受，就点上面的「重来」再开一场。
            </div>
            <div class="pending-acts">
              <el-button size="small" :loading="busy"
                         :disabled="busy || pending.can_retry === false"
                         :title="pending.can_retry === false ? '已经重说过两次' : ''"
                         @click="resume('retry')">
                让他重说
              </el-button>
              <el-button size="small" type="primary" :loading="busy" :disabled="busy"
                         @click="resume('accept')">
                就这样用
              </el-button>
            </div>
          </div>
        </div>

        <!-- 正在说话的那一句。⚠️ 没经过校验，所以不显示「仅你可见」那一块，
             也不进 turns —— 它只是一个「对方正在说」的临时画面 -->
        <div v-if="streaming" class="msg"
             :class="isLeft(streaming.speaker) ? 'msg-l' : 'msg-r'">
          <div class="avatar" :class="isLeft(streaming.speaker) ? 'av-a' : 'av-b'">
            {{ initial(streaming.speaker) }}
          </div>
          <div class="msg-main">
            <div class="msg-hd">
              <span class="msg-name">{{ nameOf(streaming.speaker) }}</span>
              <span class="msg-role">{{ streaming.speaker }}</span>
              <span class="msg-typing">正在说…</span>
            </div>
            <div class="bubble bubble-live">
              {{ streaming.speech }}<span class="caret" />
            </div>
          </div>
        </div>

        <div ref="tail" class="chat-tail" />
      </div>

      <!-- 推荐方案 -->
      <div v-if="rec" class="rec">
        <div class="rec-hd">
          推荐方案
        </div>
        <!-- ⚠️ 代码扫出来的问题条款。分三类 —— 混成一类会被当成"整条写得烂"，
             而调解员明确说过：有的是写法问题，有的只是要事先确认。
             ⚠️ 这里说的是**下面这份推荐方案**，不是上面推演用的那版 —— 必须写死，
                否则「这份方案」会被读成本轮推演方案（2026-12-01 用户反馈）。 -->
        <div v-if="rec.caution?.length" class="caution">
          <div class="caution-hd">
            ⚠️ 下面这份推荐方案，摆上桌有 <b>{{ rec.caution.length }}</b> 处会被挑
          </div>
          <div v-for="(c, i) in rec.caution" :key="i" class="caution-item">
            <span class="kind" :class="kindCls(c.kind)">{{ kindText(c.kind) }}</span>
            <span class="kind-msg">{{ c.message }}</span>
          </div>
        </div>

        <ol class="rec-plan">
          <li v-for="c in rec.plan" :key="c.clause_id">{{ c.text }}</li>
        </ol>
        <div class="rec-why"><b>为什么</b> {{ rec.why }}</div>

        <div v-if="rec.zopa?.length" class="rec-sub">逐争点接受区间</div>
        <table v-if="rec.zopa?.length" class="zopa">
          <thead><tr><th title="争点：双方谈不拢的具体事项">争点</th><th>甲方要的</th><th>乙方肯给的</th><th>结论</th></tr></thead>
          <tbody>
            <tr v-for="(z, i) in rec.zopa" :key="i">
              <td>{{ z.issue }}</td><td>{{ z.a_needs }}</td><td>{{ z.b_offers }}</td>
              <td>
                <span :class="['ov', z.overlap === '有' ? 'ov-ok' : z.overlap === '没有' ? 'ov-bad' : 'ov-warn']">
                  {{ overlapText(z.overlap) }}
                </span>
                <span v-if="z.overlap === '没有' && gapHint(z)" class="ov-gap">{{ gapHint(z) }}</span>
              </td>
            </tr>
          </tbody>
        </table>

        <div v-if="rec.unresolved?.length" class="rec-sub">还没谈成的</div>
        <ul v-if="rec.unresolved?.length" class="unresolved">
          <li v-for="(u, i) in rec.unresolved" :key="i">{{ u }}</li>
        </ul>

        <div class="rec-next"><b>AI 建议怎么推</b> {{ rec.next_move }}</div>

        <!-- ⭐ 汇报完了，接下来是「拿这版再推一步」-->
        <div class="rec-adj">
          <span class="hint">拿这份<b>推荐方案</b>往下走一版（会存成新版本并开下一场）：</span>
          <el-button size="small" type="primary" plain :disabled="!!revising"
                     @click="useRecommendation()">
            直接按推荐方案再跑一场
          </el-button>
          <el-button size="small" :loading="revising === 'toward_a'"
                     :disabled="!!revising" @click="revise('toward_a')">
            推荐方案偏向{{ nameOf(roleKeys[0]) }}
          </el-button>
          <el-button size="small" :loading="revising === 'toward_b'"
                     :disabled="!!revising" @click="revise('toward_b')">
            推荐方案偏向{{ nameOf(roleKeys[1]) }}
          </el-button>
          <el-button size="small" :disabled="!!revising" @click="writeOwn">
            自己改
          </el-button>
          <span v-if="revising" class="hint">· 读完整场对话，约 20 秒</span>
        </div>
      </div>
    </div>

    <RevisionDialog v-model="revisionOpen" :revision="revision"
                    @confirm="onRevisionConfirm" />
    <NegotiationHistoryDialog v-model="historyOpen" :case-id="caseId" @open="openHistory" />
    <ForkCompare v-model="forkCompareOpen" :source="forkSource" />
    <SensitivityDialog v-model="sensitivityOpen" :negotiation="neg"
                       @started="onScanStarted"
                       @updated="onSensitivityUpdated"
                       @failed="onScanFailed" />

    <!-- 改人设弹窗 -->
    <el-dialog v-model="editDialog" :title="`改角色设定 · ${editForm.name}`" width="560px">
      <el-form label-width="80px">
        <el-form-item label="改谁">
          <el-radio-group :model-value="editForm.role" @update:model-value="fillForm">
            <el-radio-button v-for="r in roleKeys" :key="r" :value="r">
              {{ nameOf(r) }}
            </el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="公开立场">
          <el-input v-model="editForm.position" type="textarea" :autosize="{ minRows: 2, maxRows: 4 }" />
        </el-form-item>
        <el-form-item label="私密底线">
          <el-input v-model="editForm.bottom_line" type="textarea" :autosize="{ minRows: 2, maxRows: 4 }" />
        </el-form-item>
        <el-form-item label="生活状况">
          <el-select
            v-model="editForm.life_situation"
            multiple filterable allow-create default-first-option
            :reserve-keyword="false"
            placeholder="会直接改变他能让到哪一步"
            style="width: 100%"
          >
            <el-option v-for="o in LIFE_OPTIONS" :key="o" :label="o" :value="o" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="editForm.notes" placeholder="性格、顾虑、两家恩怨" />
        </el-form-item>
      </el-form>
      <div class="hint">
        改完立刻生效，影响下一轮。已经说过的话不会变 —— 那是历史。
      </div>
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="busy" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* 顶栏和方案版本条固定，只有下面这块滚。
   否则对话一长，「本次推演基于 v3」和「下一轮」都跟着滚走了。 */
.neg { display: flex; flex-direction: column; flex: 1; min-height: 0; }
.neg-bar {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 14px; border-bottom: 1px solid var(--border);
  flex-wrap: wrap; flex: 0 0 auto;
}
/* 列布局：对话内容短的时候也要把灰底铺满，不能上半截灰下半截白 */
.neg-scroll {
  flex: 1; min-height: 0; overflow-y: auto;
  display: flex; flex-direction: column;
}
.spacer { flex: 1; }
.bg-speech { color: var(--text-3); margin-left: 6px; }

/* 敏感度扫描（P6）：一条能点回去的摘要 */
.sens-line {
  margin: 0 14px 10px; padding: 8px 12px; cursor: pointer;
  border: 1px dashed var(--border); border-radius: 8px;
  background: var(--bg); font-size: 12px; color: var(--text-2);
}
.sens-line:hover { border-color: var(--accent); color: var(--text); }
.sens-line b { color: var(--warn); }
.sens-view { color: var(--accent); margin-left: 8px; }

/* ── 起点选择 ── */
.start { padding: 16px 18px; overflow-y: auto; min-height: 0; }
.start-hd {
  font-family: var(--font-serif);
  font-size: 18px; font-weight: 600; margin-bottom: 12px;
}

.start-chosen {
  border: 1px solid var(--accent); background: var(--accent-soft);
  border-radius: 10px; padding: 12px 14px; margin-bottom: 14px;
}
.start-clauses {
  margin: 8px 0 0; padding-left: 20px;
  font-size: 13px; line-height: 1.8; color: var(--text);
}
.start-ways { display: flex; gap: 8px; flex-wrap: wrap; }
.start-sub { font-size: 12px; color: var(--text-3); margin: 16px 0 8px; }

.vers { display: flex; flex-direction: column; gap: 6px; }
.ver {
  display: flex; align-items: center; gap: 10px;
  border: 1px solid var(--border); border-radius: 8px;
  padding: 8px 12px; cursor: pointer; background: #fafbfc;
  transition: border-color .15s;
}
.ver:hover { border-color: var(--accent); }
.ver.on { border-color: var(--accent); background: var(--accent-soft); }
.ver-no { font-weight: 600; color: var(--accent); font-size: 13px; }
.ver-note {
  flex: 1; min-width: 0; font-size: 13px; color: var(--text-2);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.ver-n { font-size: 12px; color: var(--text-3); }

/* ── 轮次分隔 ── */
.round-div {
  display: flex; align-items: center; gap: 10px;
  margin: 4px 0 12px; color: var(--text-3); font-size: 12px;
}
.round-div::before, .round-div::after {
  content: ''; flex: 1; height: 1px; background: var(--border);
}

/* ── 方案快照条 ── */
.snap {
  flex: 0 0 auto;
  margin: 10px 14px 0; border: 1px solid var(--border); border-radius: 8px;
  background: #fafbfc;
  /* 下面那块是滚动区 —— 给它一条影子，别让人以为内容凭空断掉 */
  box-shadow: 0 4px 10px -6px rgba(20, 25, 35, 0.25);
  z-index: 2;
}
.snap-hd {
  display: flex; align-items: center; gap: 8px;
  padding: 8px 12px; cursor: pointer; font-size: 13px;
}
.snap-hd:hover { background: var(--accent-soft); }
.snap-k { color: var(--text-3); }
.snap-label {
  font-weight: 600; color: var(--accent);
  background: var(--accent-soft); padding: 1px 8px; border-radius: 4px;
}
.snap-n { color: var(--text-3); font-size: 12px; }
.snap-toggle { margin-left: auto; font-size: 12px; color: var(--text-3); }
.snap-list {
  margin: 0; padding: 4px 12px 12px 32px;
  font-size: 13px; line-height: 1.8; color: var(--text-2);
  border-top: 1px dashed var(--border);
}
.snap-list li { margin-top: 4px; }

/* ── 人设（固定在顶上的一条）── */
.personas {
  flex: 0 0 auto;
  display: grid; grid-template-columns: 1fr 1fr; gap: 8px;
  padding: 0 14px 10px;
}
.persona {
  display: flex; align-items: center; gap: 6px; min-width: 0;
  border: 1px solid var(--border); border-radius: 8px; padding: 5px 9px;
  background: #fafbfc; cursor: pointer; transition: border-color .15s;
}
.persona:hover { border-color: var(--accent); }
.p-name { font-weight: 600; font-size: 13px; white-space: nowrap; }
.p-role {
  font-size: 11px; background: var(--accent-soft); color: var(--accent);
  padding: 0 5px; border-radius: 4px; white-space: nowrap;
}
.p-bottom {
  flex: 1; min-width: 0;
  font-size: 12px; color: var(--text-3);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.p-bottom b { color: var(--warn); margin-right: 4px; }
.p-edit { font-size: 12px; color: var(--accent); white-space: nowrap; }

/* ── 头像 ── */
.avatar {
  flex: 0 0 auto; width: 38px; height: 38px; border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  color: #fff; font-size: 15px; font-weight: 600; user-select: none;
}
.avatar.sm { width: 24px; height: 24px; font-size: 12px; }
.av-a { background: #2c5c86; }
.av-b { background: #2f7d4f; }

/* ── 对话区 ── */
.chat {
  flex: 1 0 auto;
  background: var(--bg);
  padding: 16px 14px 8px;
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}
.chat-tail { height: 1px; }

/* 新气泡轻轻落下来 —— 200ms 足够让人看见「又一句」，又不会拖慢推演节奏 */
@keyframes msg-in {
  from { opacity: 0; transform: translateY(4px); }
  to { opacity: 1; transform: none; }
}
.msg {
  display: flex; align-items: flex-start; gap: 10px; margin-bottom: 18px;
  animation: msg-in 200ms cubic-bezier(0.16, 1, 0.3, 1);
}
.msg-r { flex-direction: row-reverse; }

/* 气泡不能太宽 —— 两边都占满整行时，「谁在说」这个信息就没了 */
.msg-main {
  display: flex; flex-direction: column; align-items: flex-start;
  min-width: 0; max-width: 66%;
}
.msg-r .msg-main { align-items: flex-end; }

.msg-hd {
  display: flex; align-items: center; gap: 6px;
  margin-bottom: 4px; font-size: 12px; color: var(--text-3);
}
.msg-r .msg-hd { flex-direction: row-reverse; }
.msg-name { font-weight: 600; color: var(--text-2); font-size: 13px; }
.msg-role {
  font-size: 11px; color: var(--accent); background: var(--accent-soft);
  padding: 0 5px; border-radius: 3px;
}
.msg-round { font-size: 11px; }

/* 气泡 + 尾巴 */
.bubble {
  position: relative;
  padding: 9px 13px; border-radius: 10px;
  font-size: 14px; line-height: 1.78;
  white-space: pre-wrap; word-break: break-word;
  text-align: left;
}
.msg-l .bubble { background: #fff; border: 1px solid var(--border); border-top-left-radius: 3px; }
.msg-r .bubble { background: #dfecfa; border: 1px solid #c8ddf3; border-top-right-radius: 3px; }

/* 正在说：虚线边框 + 闪烁光标。**必须一眼看出「这是还没说完的」**，
   否则用户会把它当成已经说完的一句，等着下一句。 */
.msg-l .bubble-live, .msg-r .bubble-live {
  border-style: dashed; opacity: .92;
}
.caret {
  display: inline-block; width: 2px; height: 1em; margin-left: 2px;
  background: var(--accent); vertical-align: -2px;
  animation: caret-blink 1s steps(2, start) infinite;
}
@keyframes caret-blink { to { visibility: hidden; } }
.msg-typing {
  font-size: 11px; color: var(--muted, #8a8a8a); margin-left: 4px;
}
.msg-pending {
  font-size: 11px; font-weight: 600; color: var(--warn);
  background: var(--warn-soft); padding: 0 6px; border-radius: 3px;
}
.bubble-pending { border-style: dashed; opacity: .95; }

/* ── 越界让步：待决定的卡片 ── */
.pending-wrap { margin-bottom: 18px; }
.pending-card {
  margin: -8px 48px 0;
  border: 1px solid var(--warn); background: var(--warn-soft);
  border-radius: 10px; padding: 10px 12px;
}
.pending-hd { font-size: 13px; font-weight: 700; color: var(--warn); }
.pending-body { margin-top: 6px; font-size: 13px; line-height: 1.7; color: var(--text); }
.pending-hint {
  margin-top: 6px; font-size: 12px; line-height: 1.6;
  color: var(--text-2);
}
.pending-acts {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  margin-top: 10px;
}

.bubble::before {
  content: ''; position: absolute; top: 11px;
  width: 0; height: 0; border-style: solid;
}
.msg-l .bubble::before {
  left: -7px;
  border-width: 6px 7px 6px 0;
  border-color: transparent var(--border) transparent transparent;
}
.msg-l .bubble::after {
  content: ''; position: absolute; top: 12px; left: -5px;
  width: 0; height: 0; border-style: solid;
  border-width: 5px 6px 5px 0;
  border-color: transparent #fff transparent transparent;
}
.msg-r .bubble::before {
  right: -7px;
  border-width: 6px 0 6px 7px;
  border-color: transparent transparent transparent #c8ddf3;
}

/* 内部状态：虚线框 + 「仅你可见」，一眼看出不是当事人说的 */
.inner {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 12px;
  margin-top: 6px; padding: 6px 10px;
  border: 1px dashed var(--border); border-radius: 8px;
  background: var(--panel);
  font-size: 12px; color: var(--text-3);
  max-width: 100%;
}
.inner-tag {
  font-size: 11px; color: var(--warn-fg); background: var(--warn-soft);
  border: 1px solid var(--warn-line);
  padding: 0 6px; border-radius: 3px;
}
.inner-i b { color: var(--text-2); font-weight: 600; margin-right: 4px; }
.src {
  margin-left: 6px; padding: 0 6px; border-radius: 3px;
  font-style: normal; font-size: 11px;
}
.src-ok { background: var(--ok-soft); color: var(--ok-fg); border: 1px solid var(--ok-line); }
.src-meh { background: var(--bg); color: var(--text-3); border: 1px solid var(--border); }
.src-bad { background: var(--bad-soft); color: var(--bad-fg); border: 1px solid var(--bad-line); font-weight: 600; }

/* ── 推荐方案 ── */
/* 全页唯一「下重笔」的地方：顶部一层很浅的墨蓝，让它压过其它面板 */
.rec {
  margin: 14px; padding: 14px;
  background: linear-gradient(180deg, var(--accent-soft), var(--panel) 140px);
  border: 1px solid var(--accent-line);
  border-radius: var(--radius);
  box-shadow: 0 2px 12px rgba(44, 92, 134, 0.10);
}
.rec-hd {
  font-family: var(--font-serif);
  font-weight: 600; font-size: 17px; margin-bottom: 10px; color: var(--accent-fg);
}
.rec-hd .hint { font-weight: 400; margin-left: 6px; }
.rec-plan { margin: 0 0 12px; padding-left: 20px; line-height: 1.9; }

/* 注意：整体中性卡片 + 左色条，标签用各自语义色 —— 不再整块铺红 */
.caution {
  border: 1px solid var(--border); border-left: 4px solid var(--bad);
  background: var(--panel);
  border-radius: var(--radius); padding: 10px 12px; margin-bottom: 12px;
}
.caution-hd { font-size: 13px; font-weight: 600; color: var(--bad-fg); line-height: 1.7; }
.caution-hd .hint { font-weight: 400; }
.caution-item {
  display: flex; gap: 8px; align-items: baseline;
  margin-top: 8px; font-size: 12px; line-height: 1.7; color: var(--text);
}
.kind {
  flex: 0 0 auto; font-size: 11px; font-weight: 600;
  padding: 0 7px; border-radius: 4px; white-space: nowrap;
}
.kind-reject { background: var(--bad-soft); color: var(--bad-fg); border: 1px solid var(--bad-line); }
.kind-useless { background: var(--warn-soft); color: var(--warn-fg); border: 1px solid var(--warn-line); }
.kind-confirm { background: var(--accent-soft); color: var(--accent-fg); border: 1px solid var(--accent-line); }
/* 第四类：条款本意没问题、当事人也愿意，但司法确认环节会被驳 */
.kind-flaw { background: var(--bg); color: var(--text-2); border: 1px solid var(--border); }
.kind-msg { flex: 1; }
.rec-why {
  background: var(--bg); padding: 10px 12px; border-radius: 8px;
  font-size: 13px; line-height: 1.7; color: var(--text-2);
}
.rec-why b { color: var(--text); margin-right: 6px; }
.rec-sub { font-size: 12px; color: var(--text-3); margin: 14px 0 6px; }
.zopa { width: 100%; border-collapse: collapse; font-size: 12px; }
.zopa th, .zopa td { border: 1px solid var(--border); padding: 6px 8px; text-align: left; }
.zopa th { background: #fafbfc; font-weight: 600; color: var(--text-2); }
.ov { padding: 1px 8px; border-radius: 20px; font-size: 11px; }
.ov-ok { background: var(--ok-soft); color: var(--ok); }
.ov-warn { background: var(--warn-soft); color: var(--warn); }
.ov-bad { background: var(--bad-soft); color: var(--bad); }
.ov-gap { margin-left: 4px; font-size: 10.5px; color: var(--text-3); }
.unresolved { margin: 0; padding-left: 20px; font-size: 13px; color: var(--text-2); line-height: 1.8; }
.rec-next {
  margin-top: 14px; padding: 10px 12px; background: var(--accent-soft);
  border-radius: 8px; font-size: 13px; line-height: 1.7;
}
.rec-next b { color: var(--accent); margin-right: 6px; }
.rec-adj {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  margin-top: 12px; padding-top: 12px; border-top: 1px dashed var(--border);
}
</style>
