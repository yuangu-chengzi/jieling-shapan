<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import CaseForm from '../components/CaseForm.vue'
import ClauseCard from '../components/ClauseCard.vue'
import RejectionList from '../components/RejectionList.vue'
import TranslateDialog from '../components/TranslateDialog.vue'

const props = defineProps({ caseId: { type: String, required: true } })
const emit = defineEmits(['back'])

const detail = ref(null)
const clauses = ref([])
const plans = ref([])
const runs = ref([])
const activePlan = ref(null)      // 当前基于哪个版本
const planDirty = ref(false)      // 条款改过没保存

const jobId = ref('')
const job = ref(null)
const viewingRun = ref(null)      // 正在看的历史记录
const error = ref('')
const editing = ref(false)
const saving = ref(false)
const editDialog = ref(false)
const editForm = ref(null)
const editSaving = ref(false)
const translateOpen = ref(false)
let timer = null

const running = computed(() => job.value?.status === 'running')
const liveResult = computed(() => job.value?.result || null)
const result = computed(() => viewingRun.value?.result || liveResult.value)
const judge = computed(() => result.value?.judge || null)
const warnings = computed(() => result.value?.warnings || [])
const editable = computed(() => editing.value && !running.value)

const roleLabel = (key) => {
  const fromResult = result.value?.[key]?.role_key
  if (fromResult) return fromResult
  return detail.value?.parties?.[key === 'party_a' ? 0 : 1]?.role || key
}
const nameOf = (key) => {
  const fromResult = result.value?.[key]?.name
  if (fromResult) return fromResult
  return detail.value?.parties?.[key === 'party_a' ? 0 : 1]?.name || key
}
function reactionFor(key, clauseId) {
  return result.value?.[key]?.reactions?.find((r) => r.clause_id === clauseId) || null
}

async function load() {
  stopPolling()
  job.value = null
  viewingRun.value = null
  error.value = ''
  planDirty.value = false
  editing.value = false
  const c = await api.getCase(props.caseId)
  detail.value = c
  plans.value = c.plans || []
  runs.value = c.runs || []
  const latest = plans.value[plans.value.length - 1]
  if (latest) selectPlan(latest)
  else clauses.value = [{ clause_id: '1', text: '' }]
}

function selectPlan(p) {
  activePlan.value = p
  clauses.value = p.clauses.map((x) => ({ ...x }))
  planDirty.value = false
}

function onEditText(i, text) {
  clauses.value[i].text = text
  planDirty.value = true
}

function addClause() {
  const used = clauses.value.map((c) => Number(c.clause_id)).filter((n) => !isNaN(n))
  const next = String((used.length ? Math.max(...used) : 0) + 1)
  clauses.value.push({ clause_id: next, text: '' })
  planDirty.value = true
}
function removeClause(i) {
  clauses.value.splice(i, 1)
  planDirty.value = true
}

async function saveVersion() {
  saving.value = true
  try {
    const p = await api.createPlan(props.caseId, clauses.value, '')
    plans.value.push(p)
    activePlan.value = p
    planDirty.value = false
    ElMessage.success(`已存为 v${p.version}`)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

async function start() {
  if (clauses.value.some((c) => !c.text.trim())) return ElMessage.warning('有条款还是空的')
  error.value = ''
  viewingRun.value = null
  job.value = { status: 'running', step_label: '正在提交', progress: 0.02 }
  try {
    const { job_id } = await api.simulate(
      props.caseId, clauses.value, activePlan.value?.plan_id || null)
    jobId.value = job_id
    poll()
  } catch (e) {
    error.value = e.message
    job.value = null
    ElMessage.error(e.message)
  }
}

function poll() {
  stopPolling()
  timer = setInterval(async () => {
    try {
      const j = await api.getJob(jobId.value)
      job.value = j
      if (j.status !== 'running') {
        stopPolling()
        if (j.status === 'failed') error.value = j.error?.message || '预演失败'
        else refreshRuns()
      }
    } catch (e) {
      stopPolling()
      error.value = e.message
    }
  }, 1500)
}
function stopPolling() {
  if (timer) { clearInterval(timer); timer = null }
}

function openEdit() {
  // 深拷贝，改到一半点取消不能污染原数据
  editForm.value = JSON.parse(JSON.stringify({
    title: detail.value.title,
    summary: detail.value.summary,
    parties: detail.value.parties,
  }))
  editDialog.value = true
}

async function saveEdit() {
  if (!editForm.value.title.trim()) return ElMessage.warning('案子得有个名字')
  if (editForm.value.parties.some((p) => !p.name.trim()))
    return ElMessage.warning('当事人不能留空')
  editSaving.value = true
  try {
    await api.patchCase(props.caseId, {
      title: editForm.value.title.trim(),
      summary: editForm.value.summary.trim(),
      parties: editForm.value.parties.map((p) => ({ ...p, name: p.name.trim() })),
    })
    editDialog.value = false
    ElMessage.success('改好了')
    await load()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    editSaving.value = false
  }
}

async function refreshRuns() {
  try {
    const c = await api.getCase(props.caseId)
    runs.value = c.runs || []
  } catch { /* 忽略 */ }
}

async function openRun(r) {
  if (r.status !== 'done') return
  try {
    const full = await api.getRun(r.run_id)
    viewingRun.value = full
    clauses.value = full.clauses.map((x) => ({ ...x }))
  } catch (e) {
    ElMessage.error(e.message)
  }
}

watch(() => props.caseId, load)
onMounted(load)
onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="wb">
    <div class="wb-hd">
      <el-button link @click="emit('back')">← 案子列表</el-button>
      <span class="wb-title">{{ detail?.title }}</span>
      <el-tag v-if="viewingRun" size="small" type="warning" effect="plain">
        正在看历史记录（{{ viewingRun.created_at?.slice(0, 16).replace('T', ' ') }}）
      </el-tag>
      <div class="spacer" />
      <el-button size="small" @click="translateOpen = true">翻译一句话</el-button>
      <el-button size="small" :disabled="running" @click="openEdit">编辑案子</el-button>
    </div>

    <TranslateDialog
      v-model="translateOpen"
      :case-id="caseId"
      :parties="detail?.parties || []"
    />

    <el-dialog v-model="editDialog" title="编辑案子" width="660px" :close-on-click-modal="false">
      <CaseForm v-if="editForm" v-model="editForm" allow-remove-party />
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="editSaving" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>

    <div class="board">
      <!-- 左 -->
      <section class="col">
        <div class="panel">
          <div class="panel-hd">案情</div>
          <div class="panel-bd"><div class="summary">{{ detail?.summary }}</div></div>
        </div>

        <div class="panel">
          <div class="panel-hd">当事人</div>
          <div class="panel-bd">
            <div v-for="p in detail?.parties || []" :key="p.role" class="party">
              <div class="party-role">{{ p.role }}</div>
              <div class="party-body">
                <div class="party-name">{{ p.name }}</div>
                <div class="party-pos">{{ p.position }}</div>
                <div v-if="p.life_situation?.length" class="life-tags">
                  <el-tag v-for="t in p.life_situation" :key="t" size="small" effect="plain">
                    {{ t }}
                  </el-tag>
                </div>
                <div v-if="p.bottom_line" class="cond">
                  <b>底线（仅你可见）：</b>{{ p.bottom_line }}
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-hd">
            预演历史
            <span class="sub">{{ runs.length }} 次</span>
          </div>
          <div class="panel-bd">
            <div v-if="!runs.length" class="hint">还没跑过</div>
            <div
              v-for="r in runs"
              :key="r.run_id"
              class="run-row"
              :class="{ active: viewingRun?.run_id === r.run_id }"
              @click="openRun(r)"
            >
              <span class="run-time">{{ r.created_at?.slice(5, 16).replace('T', ' ') }}</span>
              <el-tag
                v-if="r.overall"
                size="small"
                :type="r.overall === '能成' ? 'success' : r.overall === '谈不成' ? 'danger' : 'warning'"
                effect="plain"
              >{{ r.overall }}</el-tag>
              <span class="hint">{{ r.rejection_count }} 个打回点</span>
            </div>
          </div>
        </div>
      </section>

      <!-- 中 -->
      <section class="col">
        <div class="panel">
          <div class="panel-hd">
            方案桌
            <el-select
              v-if="plans.length"
              :model-value="activePlan?.plan_id"
              size="small"
              style="width: 150px"
              @update:model-value="(id) => selectPlan(plans.find((p) => p.plan_id === id))"
            >
              <el-option
                v-for="p in plans"
                :key="p.plan_id"
                :label="`v${p.version}${p.note ? ' · ' + p.note : ''}`"
                :value="p.plan_id"
              />
            </el-select>
            <span v-if="planDirty" class="hint" style="color: var(--warn)">· 未保存的修改</span>
            <div class="spacer" />
            <el-button size="small" :disabled="running" @click="editing = !editing">
              {{ editing ? '完成修改' : '编辑' }}
            </el-button>
            <el-button v-if="editing" size="small" @click="addClause">加一条</el-button>
            <el-button
              v-if="editing && planDirty"
              size="small"
              type="success"
              :loading="saving"
              @click="saveVersion"
            >存为新版本</el-button>
            <el-button type="primary" size="small" :loading="running" :disabled="running" @click="start">
              {{ result ? '重新推演' : '开始推演' }}
            </el-button>
          </div>

          <div v-if="running" style="padding: 12px 14px; border-bottom: 1px solid var(--border)">
            <el-progress :percentage="Math.round((job?.progress || 0) * 100)"
                         :stroke-width="6" :show-text="false" />
            <div class="hint" style="margin-top: 6px">{{ job?.step_label }}</div>
          </div>

          <div class="panel-bd">
            <ClauseCard
              v-for="(c, i) in clauses"
              :key="c.clause_id"
              :clause="c"
              :reaction-a="reactionFor('party_a', c.clause_id)"
              :reaction-b="reactionFor('party_b', c.clause_id)"
              :name-a="nameOf('party_a')"
              :name-b="nameOf('party_b')"
              :editable="editable"
              @update:text="(t) => onEditText(i, t)"
              @remove="removeClause(i)"
            />
            <div v-if="!clauses.length" class="hint">还没有条款，点「编辑」后加一条</div>
          </div>
        </div>

        <div v-if="result" class="panel">
          <div class="panel-hd">双方整体态度</div>
          <div class="panel-bd">
            <div v-for="k in ['party_a', 'party_b']" :key="k" class="party">
              <div class="party-role">{{ roleLabel(k) }}</div>
              <div class="party-body">
                <div class="party-name">{{ result[k]?.name }}</div>
                <div class="party-pos">{{ result[k]?.overall }}</div>
                <div v-if="result[k]?.bottom_line_hint" class="cond">
                  <b>底线（仅裁判可见）：</b>{{ result[k].bottom_line_hint }}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 右 -->
      <section class="col">
        <div class="panel">
          <div class="panel-hd">结论与打回点</div>
          <div class="panel-bd">
            <el-alert v-if="error" :title="error" type="error" :closable="false"
                      show-icon style="margin-bottom: 12px" />
            <RejectionList :judge="judge" :warnings="warnings" />
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.wb { display: flex; flex-direction: column; height: 100%; min-height: 0; }
.wb-hd {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 20px;
  background: var(--panel);
  border-bottom: 1px solid var(--border);
}
.wb-title { font-weight: 600; font-size: 15px; }
.run-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 8px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 12px;
}
.run-row:hover { background: var(--bg); }
.run-row.active { background: var(--accent-soft); }
.run-time { color: var(--text-2); font-variant-numeric: tabular-nums; }
.life-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
</style>
