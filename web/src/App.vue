<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Loading } from '@element-plus/icons-vue'
import { api } from './api'
import ClauseCard from './components/ClauseCard.vue'
import RejectionList from './components/RejectionList.vue'

const loading = ref(true)
const cases = ref([])
const currentId = ref('')
const detail = ref(null)
const clauses = ref([])
const model = ref('')

const jobId = ref('')
const job = ref(null)
const error = ref('')
const editing = ref(false)   // 默认显示文字，想改再切编辑
let timer = null

const running = computed(() => job.value?.status === 'running')
const result = computed(() => job.value?.result || null)
const judge = computed(() => result.value?.judge || null)
const warnings = computed(() => result.value?.warnings || [])
const editable = computed(() => editing.value && !running.value)

// 后端用 party_a / party_b 做键，但 role_key 给的是「甲方」「乙方」。
// 这两个不能直接比 —— 之前写成 role_key === 'party_a'，永远不成立。
const roleLabel = (key) => {
  const fromResult = result.value?.[key]?.role_key
  if (fromResult) return fromResult
  const idx = key === 'party_a' ? 0 : 1
  return detail.value?.parties?.[idx]?.role || key
}

const nameOf = (key) => {
  const fromResult = result.value?.[key]?.name
  if (fromResult) return fromResult
  const idx = key === 'party_a' ? 0 : 1
  return detail.value?.parties?.[idx]?.name || key
}

function reactionFor(key, clauseId) {
  const p = result.value?.[key]
  return p?.reactions?.find((r) => r.clause_id === clauseId) || null
}

async function loadCases() {
  const { cases: list } = await api.listCases()
  cases.value = list
  if (list.length && !currentId.value) currentId.value = list[0].case_id
}

async function loadCase(id) {
  stopPolling()
  job.value = null
  jobId.value = ''
  error.value = ''
  const c = await api.getCase(id)
  detail.value = c
  clauses.value = c.plan.map((p) => ({ ...p }))
}

async function onSelect(id) {
  await loadCase(id)
}

async function start() {
  if (!clauses.value.length) return
  error.value = ''
  job.value = { status: 'running', step_label: '正在提交', progress: 0.02 }
  try {
    const { job_id } = await api.simulate(
      currentId.value,
      clauses.value.map((c) => ({ clause_id: c.clause_id, text: c.text }))
    )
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
      if (j.status !== 'running') stopPolling()
      if (j.status === 'failed') error.value = j.error?.message || '推演失败'
    } catch (e) {
      stopPolling()
      error.value = e.message
    }
  }, 1500)
}

function stopPolling() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

onMounted(async () => {
  try {
    const [h] = await Promise.all([api.health(), loadCases()])
    model.value = h.llm
    if (currentId.value) await loadCase(currentId.value)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="app">
    <header class="topbar">
      <div class="brand">
        <span class="dot" />解铃沙盘
        <small>调解方案预演</small>
      </div>

      <el-select
        v-model="currentId"
        placeholder="选择案子"
        style="width: 220px"
        :disabled="running"
        @change="onSelect"
      >
        <el-option
          v-for="c in cases"
          :key="c.case_id"
          :label="c.title"
          :value="c.case_id"
        />
      </el-select>

      <div class="spacer" />
      <span class="model-tag">{{ model ? `模型：${model}` : '' }}</span>
    </header>

    <main v-if="!loading" class="board">
      <!-- 左：案情 + 当事人 -->
      <section class="col">
        <div class="panel">
          <div class="panel-hd">
            案情
            <span class="sub">{{ detail?.title }}</span>
          </div>
          <div class="panel-bd">
            <div class="summary">{{ detail?.summary }}</div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-hd">当事人</div>
          <div class="panel-bd">
            <div v-for="p in detail?.parties || []" :key="p.role" class="party">
              <div class="party-role">{{ p.role }}</div>
              <div class="party-body">
                <div class="party-name">{{ p.name }}</div>
                <div class="party-pos">{{ p.position }}</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 中：方案桌 -->
      <section class="col">
        <div class="panel">
          <div class="panel-hd">
            方案桌
            <span class="sub">{{ clauses.length }} 条{{ editing ? ' · 修改中' : '' }}</span>
            <div class="spacer" />
            <el-button
              :type="editing ? 'success' : 'default'"
              :disabled="running"
              @click="editing = !editing"
            >
              {{ editing ? '完成修改' : '编辑方案' }}
            </el-button>
            <el-button
              type="primary"
              :loading="running"
              :disabled="running || !clauses.length"
              @click="start"
            >
              {{ result ? '重新推演' : '开始推演' }}
            </el-button>
          </div>

          <div v-if="running" style="padding: 12px 14px; border-bottom: 1px solid var(--border)">
            <el-progress
              :percentage="Math.round((job?.progress || 0) * 100)"
              :stroke-width="6"
              :show-text="false"
            />
            <div class="hint" style="margin-top: 6px">{{ job?.step_label }}</div>
          </div>

          <div class="panel-bd">
            <ClauseCard
              v-for="c in clauses"
              :key="c.clause_id"
              :clause="c"
              :reaction-a="reactionFor('party_a', c.clause_id)"
              :reaction-b="reactionFor('party_b', c.clause_id)"
              :name-a="nameOf('party_a')"
              :name-b="nameOf('party_b')"
              :editable="editable"
              @update:text="(t) => (c.text = t)"
            />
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
                <div class="cond" v-if="result[k]?.bottom_line_hint">
                  <b>底线（仅裁判可见）：</b>{{ result[k].bottom_line_hint }}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 右：结论 + 打回点 -->
      <section class="col">
        <div class="panel">
          <div class="panel-hd">结论与打回点</div>
          <div class="panel-bd">
            <el-alert
              v-if="error"
              :title="error"
              type="error"
              :closable="false"
              show-icon
              style="margin-bottom: 12px"
            />
            <RejectionList :judge="judge" :warnings="warnings" />
          </div>
        </div>
      </section>
    </main>

    <div v-else class="empty" style="height: 100%">
      <el-icon class="is-loading" :size="22"><Loading /></el-icon>
      <div>加载中…</div>
    </div>
  </div>
</template>
